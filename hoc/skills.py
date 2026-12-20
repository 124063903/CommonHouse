"""议员 Agent：让议员直接产出可用的文件、文本、图表和资料。

三个内置技能：
    proposal  提案起草      —— 背景、依据、措施、预算、风险、请求事项
    debate    辩论提纲      —— 立场、论据、预判反驳、质询问题
    research  调研备忘      —— 问题拆解、证据、待核实项、建议
    document  自由成文      —— 按指令写任意文档

产物统一落到 outputs/：Markdown 必存，装了 python-docx 时同时导出 .docx。
知识库检索、跨会议记忆、附件文本都会进入上下文，议员不是凭空写。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import config as cfgmod
from . import data_tools, media
from .knowledge import KnowledgeBase
from .llm import LLMClient, LLMError
from .memory import MemoryStore
from .models import MP

StreamCallback = Callable[[str], None] | None
ProgressCallback = Callable[[str, str], None] | None


@dataclass(frozen=True)
class AgentSkill:
    key: str
    name: str
    description: str
    task_template: str
    output_format: str
    category: str = "写作"
    handler: str = "llm"          # llm / web_research / data / chart / image / vision / kb
    file_mode: str = "none"       # none / text / data / image


SKILLS: dict[str, AgentSkill] = {
    "proposal": AgentSkill(
        key="proposal",
        name="提案起草",
        description="把动议或想法写成可提交的正式提案文件",
        task_template="""围绕下面的议题起草一份正式提案：
【议题】{task}
要求结构：
1. 背景与问题（现状、数据、为什么现在要做）
2. 依据（法律/规则/常识/知识库资料，注明哪些是待核实）
3. 具体方案（分步骤、责任主体、时间表）
4. 资源与预算（人力、钱、时间，给区间）
5. 风险与退出条件（最坏情况、止损线）
6. 请求议会决定的事项（一句话）
""",
        output_format="Markdown，一级标题为提案名，正文不超过 1200 字。",
    ),
    "debate": AgentSkill(
        key="debate",
        name="辩论提纲",
        description="为一场辩论准备立论、论据与反驳",
        task_template="""为下面的议题准备一份辩论提纲：
【议题】{task}
要求：
1. 我方立场（一句话）
2. 三条核心论据（每条给出数据位或可核验来源）
3. 预判对方最强反驳，以及回应
4. 三个质询问题
5. 收尾表态（可被会议记录的一句话）
""",
        output_format="Markdown，条目化，不超过 800 字。",
    ),
    "research": AgentSkill(
        key="research",
        name="调研备忘",
        description="拆解问题、整理证据、列出待核实项",
        task_template="""就下面的问题写一份调研备忘：
【问题】{task}
要求：
1. 问题拆解（3~5 个子问题）
2. 已有证据（来自知识库/附件，逐条标注来源；没有来源就写“待核实”）
3. 关键不确定性（最影响结论的 2~3 个变量）
4. 下一步核实计划（找谁、查什么、多久）
5. 初步建议（明确条件，不要绝对化）
""",
        output_format="Markdown，不超过 900 字。",
    ),
    "document": AgentSkill(
        key="document",
        name="自由成文",
        description="按你的指令直接写一份文档",
        task_template="""按下面的要求完成文档：
【要求】{task}
""",
        output_format="Markdown，结构自定，专业、克制、可直接使用。",
        category="写作",
    ),
    "summarize": AgentSkill(
        key="summarize",
        name="文档摘要",
        description="长文/报告/PDF 摘录或附件，提炼结论、数据与待办",
        task_template="""阅读下面的材料，输出一份可执行摘要：
【关注点】{task}
要求：
1. 一句话结论；
2. 5~8 条关键事实（区分原文事实与推断）；
3. 关键数字/日期/责任主体；
4. 待核实项与下一步动作；
5. 不超过 900 字。
""",
        output_format="Markdown，先结论后细节，引用原文时标注“原文”。",
        category="文档",
        file_mode="text",
    ),
    "review": AgentSkill(
        key="review",
        name="文件审阅",
        description="审阅合同、公文、方案或报告，找风险、漏洞与不一致",
        task_template="""以专业审阅人的身份审阅下面的文件：
【审阅重点】{task}
要求：
1. 先列“必须修改”的问题（风险最高）；
2. 再列“建议修改”（表述、结构、可执行性）；
3. 指出前后不一致、缺失条款、无法核验的数据；
4. 每条给出修改建议；
5. 不做法律意见的绝对承诺，涉及法律/合规的写“需专业确认”。
""",
        output_format="Markdown，按严重程度排序，问题与建议分开。",
        category="文档",
        file_mode="text",
    ),
    "minutes": AgentSkill(
        key="minutes",
        name="会议纪要整理",
        description="把录音转写/聊天记录/零散笔记整理成正式会议纪要",
        task_template="""把下面的材料整理成正式会议纪要：
【补充要求】{task}
结构：
1. 会议基本信息（缺的写待补）
2. 议题与背景
3. 讨论要点（按发言人/观点归类）
4. 形成的决定（区分已决定/待确认）
5. 行动项（责任人、时限、验收）
6. 遗留问题与下次议程
""",
        output_format="Markdown，正式、克制，不添加材料中没有的决定。",
        category="文档",
        file_mode="text",
    ),
    "translate": AgentSkill(
        key="translate",
        name="翻译与润色",
        description="中英互译，或把口语、AI 腔改成正式书面表达",
        task_template="""完成下面的语言任务：
【要求】{task}
规则：
1. 保留专有名词、数字和引用；
2. 不增加原文没有的信息；
3. 如果是润色，指出主要改动类型；
4. 输出可直接使用的版本。
""",
        output_format="Markdown，必要时给出“直译/意译”或“修改前/修改后”对照。",
        category="语言",
        file_mode="text",
    ),
    "web_research": AgentSkill(
        key="web_research",
        name="联网资料查阅",
        description="ReAct 搜索/抓页/归纳，并把结果写入该议员私有知识库",
        task_template="""围绕下面的主题做一次联网调研：
【主题】{task}
""",
        output_format="Markdown 调研简报，带来源；完成后自动入私有知识库。",
        category="调研",
        handler="web_research",
    ),
    "data": AgentSkill(
        key="data",
        name="数据分析",
        description="读取 CSV/TSV/XLSX/JSON，做字段概况、统计与解读",
        task_template="""分析这份数据：
【问题】{task}
""",
        output_format="Markdown 数据报告：概况、字段统计、预览、分析要点。",
        category="数据",
        handler="data",
        file_mode="data",
    ),
    "chart": AgentSkill(
        key="chart",
        name="图表生成",
        description="从 CSV/Excel 自动识别数值列，生成 PNG 或 SVG 图表",
        task_template="""为这份数据生成图表：
【要求】{task}
""",
        output_format="图表文件 + 一段说明；PNG 需要 matplotlib，否则输出 SVG。",
        category="数据",
        handler="chart",
        file_mode="data",
    ),
    "image": AgentSkill(
        key="image",
        name="图片生成",
        description="按提示词生成配图、封面、示意图或概念图",
        task_template="""生成图片：
【画面要求】{task}
""",
        output_format="图片文件（PNG/JPG），并附提示词与文件路径。",
        category="视觉",
        handler="image",
    ),
    "vision": AgentSkill(
        key="vision",
        name="图片阅读",
        description="读图片中的文字、表格、界面或场景；需视觉模型或本机 OCR",
        task_template="""阅读这张图片：
【关注点】{task}
""",
        output_format="Markdown：图片信息、可见文字/数据、结论与不确定处。",
        category="视觉",
        handler="vision",
        file_mode="image",
    ),
    "kb": AgentSkill(
        key="kb",
        name="知识库问答",
        description="只基于全局库与该议员私有库回答，附资料编号",
        task_template="""只根据知识库资料回答问题：
【问题】{task}
""",
        output_format="Markdown，先结论后依据；依据用 [资料n] 标注，缺资料就说缺。",
        category="知识",
        handler="kb",
    ),
    "learn": AgentSkill(
        key="learn",
        name="自学习",
        description="联网调研 → 写入私有知识库 → 更新人格档案与学习笔记",
        task_template="""学习主题：{task}
""",
        output_format="调研简报 + 入库统计 + 人格文件更新。",
        category="成长",
        handler="learning",
    ),
}


@dataclass
class Artifact:
    title: str
    text: str
    skill: str
    mp_name: str
    md_path: Path | None = None
    docx_path: Path | None = None
    assets: list[str] = field(default_factory=list)
    error: str = ""

    def summary(self) -> str:
        parts = [f"{self.mp_name} · {SKILLS[self.skill].name}"]
        if self.md_path:
            parts.append(f"MD：{self.md_path}")
        if self.docx_path:
            parts.append(f"DOCX：{self.docx_path}")
        if self.assets:
            parts.append("附件：" + "、".join(str(p) for p in self.assets))
        if self.error:
            parts.append(f"警告：{self.error}")
        return "　".join(parts)


def _slug(text: str, limit: int = 24) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", text or "output").strip("_")
    return (cleaned or "output")[:limit]


def _strip_markdown(text: str) -> str:
    text = re.sub(r"`{1,3}", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    return text


def write_docx(markdown: str, path: Path, title: str) -> bool:
    """尽量把 Markdown 转成结构简单的 docx；没装 python-docx 就跳过。"""
    try:
        from docx import Document  # type: ignore
    except ImportError:
        return False
    doc = Document()
    doc.add_heading(title, level=0)
    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if line.startswith("### "):
            doc.add_heading(_strip_markdown(line[4:]), level=3)
        elif line.startswith("## "):
            doc.add_heading(_strip_markdown(line[3:]), level=2)
        elif line.startswith("# "):
            doc.add_heading(_strip_markdown(line[2:]), level=1)
        elif re.match(r"^\s*[-*]\s+", line):
            doc.add_paragraph(_strip_markdown(re.sub(r"^\s*[-*]\s+", "", line)), style="List Bullet")
        elif re.match(r"^\s*\d+[.、)]\s+", line):
            doc.add_paragraph(
                _strip_markdown(re.sub(r"^\s*\d+[.、)]\s+", "", line)), style="List Number"
            )
        else:
            doc.add_paragraph(_strip_markdown(line))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return True


class MPAgent:
    def __init__(
        self,
        client: LLMClient,
        kb: KnowledgeBase | None,
        cfg: dict[str, Any],
        memory: MemoryStore | None = None,
    ) -> None:
        self.client = client
        self.kb = kb
        self.cfg = cfg
        self.memory = memory

    # ------------------------------------------------------------ 上下文
    def _kb_block(self, mp: MP, task: str) -> str:
        if not self.kb or not self.cfg.get("skills", {}).get("inject_kb", True):
            return ""
        try:
            hits = self.kb.search(task, ["global", mp.mp_id], top_k=4)
        except Exception:
            return ""
        if not hits:
            return ""
        from .prompts import format_snippets

        return format_snippets(hits)

    def _memory_block(self, mp: MP, task: str) -> str:
        if not self.memory:
            return ""
        try:
            return self.memory.render_prompt(mp.mp_id, task, 2)
        except Exception:
            return ""

    def _system_prompt(self, mp: MP, task: str) -> str:
        from .prompts import mp_system_prompt

        base = mp_system_prompt(mp, "life", self._memory_block(mp, task))
        return (
            base
            + "\n\n【议员 Agent 模式】\n"
            "现在你不在辩论，而是在替用户干活：输出一份可直接使用的文档。\n"
            "保持你的人格与判断，但不要写成发言稿；不要问候、不要自述、不要“作为AI”。\n"
            "事实与推断要分开；不确定的信息明确标注“待核实”。"
        )

    # ------------------------------------------------------------ 执行
    def run(
        self,
        mp: MP,
        skill_key: str,
        task: str,
        attach_text: str = "",
        attach_path: str | Path | None = None,
        stream_cb: StreamCallback = None,
        progress_cb: ProgressCallback = None,
        save: bool = True,
    ) -> Artifact:
        skill = SKILLS.get(skill_key) or SKILLS["document"]
        task = (task or "").strip()
        if not task:
            raise ValueError("任务描述不能为空")
        if skill.handler == "learning":
            raise ValueError("自学习请从「议员 Agent → 自学习」进入")
        if skill.handler == "web_research":
            artifact = self._run_web_research(mp, task, progress_cb)
        elif skill.handler == "data":
            artifact = self._run_data(mp, task, attach_path)
        elif skill.handler == "chart":
            artifact = self._run_chart(mp, task, attach_path)
        elif skill.handler == "image":
            artifact = self._run_image(mp, task)
        elif skill.handler == "vision":
            artifact = self._run_vision(mp, task, attach_path)
        else:
            artifact = self._run_llm(mp, skill, task, attach_text, stream_cb)
        if save:
            self.save_artifact(artifact, mp)
        return artifact

    def _run_llm(
        self,
        mp: MP,
        skill: AgentSkill,
        task: str,
        attach_text: str = "",
        stream_cb: StreamCallback = None,
    ) -> Artifact:
        parts = [skill.task_template.format(task=task)]
        kb_block = self._kb_block(mp, task)
        if kb_block:
            parts += ["", kb_block]
        if attach_text.strip():
            clipped = attach_text.strip()[:12000]
            parts += ["", "【用户附件内容（节选）】", clipped]
        parts += ["", f"【输出要求】{skill.output_format}"]

        messages = [
            {"role": "system", "content": self._system_prompt(mp, task)},
            {"role": "user", "content": "\n".join(parts)},
        ]
        override = dict(mp.llm)
        override["max_tokens"] = max(
            int(override.get("max_tokens", 900)),
            int(self.cfg.get("skills", {}).get("max_chars", 4000) // 2),
        )

        error = ""
        chunks: list[str] = []
        try:
            if stream_cb:
                for piece in self.client.stream(messages, override):
                    chunks.append(piece)
                    stream_cb(piece)
                text = "".join(chunks).strip()
            else:
                text = self.client.chat(messages, override).strip()
        except LLMError as exc:
            error = str(exc)
            text = "".join(chunks).strip()
            if not text:
                text = f"# {task}\n\n（模型调用失败：{error}）"
        except KeyboardInterrupt:
            raise

        return Artifact(
            title=task[:30] or skill.name,
            text=text,
            skill=skill.key,
            mp_name=mp.name,
            error=error,
        )

    def _run_web_research(
        self, mp: MP, task: str, progress_cb: ProgressCallback = None
    ) -> Artifact:
        from .research import ResearchAgent, import_result

        def step(kind: str, message: str) -> None:
            if progress_cb:
                try:
                    progress_cb(kind, message)
                except Exception:
                    pass

        try:
            research = ResearchAgent(
                self.client, self.cfg, on_step=step, llm_override=mp.llm
            ).run(task)
        except Exception as exc:
            return Artifact(
                title=task[:30] or "联网调研",
                text=f"# 联网调研：{task}\n\n调研失败：{exc}",
                skill="web_research",
                mp_name=mp.name,
                error=str(exc),
            )
        lines = [
            f"# 联网调研：{task}",
            "",
            research.summary.strip() or "（没有生成调研简报）",
            "",
            "## 来源",
            "",
        ]
        for i, page in enumerate(research.pages[:10], 1):
            lines.append(f"{i}. {page.title or page.url}　{page.url}")
        if not research.pages:
            for i, hit in enumerate(research.hits[:10], 1):
                lines.append(f"{i}. {hit.title}　{hit.url}")
        stats = {"docs": 0, "chunks": 0, "failed": []}
        if self.kb is not None:
            try:
                stats = import_result(
                    self.kb, research, scope=mp.mp_id, tags=["Agent调研"]
                )
                lines += [
                    "",
                    "## 知识库归属",
                    "",
                    f"- 已写入 {mp.name} 私有库：{stats.get('docs', 0)} 篇 / "
                    f"{stats.get('chunks', 0)} 个分块",
                ]
            except Exception as exc:
                lines += ["", f"- 知识库写入失败：{exc}"]
        error = research.error or ""
        if stats.get("failed"):
            error = (error + "；部分入库失败：" + "；".join(stats["failed"][:3])).strip("；")
        return Artifact(
            title=f"联网调研：{task[:24]}",
            text="\n".join(lines).strip() + "\n",
            skill="web_research",
            mp_name=mp.name,
            error=error,
        )

    def _run_data(self, mp: MP, task: str, attach_path: str | Path | None) -> Artifact:
        if not attach_path:
            raise ValueError("数据分析需要选择一个 CSV / TSV / XLSX / JSON 文件")
        try:
            text = data_tools.analyze_table(
                attach_path, task, self.client, mp, self.cfg
            )
            error = ""
        except Exception as exc:
            text = f"# 数据分析失败\n\n文件：{attach_path}\n\n{exc}"
            error = str(exc)
        return Artifact(
            title=f"数据分析：{Path(attach_path).name}",
            text=text,
            skill="data",
            mp_name=mp.name,
            error=error,
        )

    def _run_chart(self, mp: MP, task: str, attach_path: str | Path | None) -> Artifact:
        if not attach_path:
            raise ValueError("图表生成需要选择一个 CSV / TSV / XLSX / JSON 文件")
        try:
            chart_path, note = data_tools.make_chart(attach_path, self.cfg)
            text = "\n".join(
                [
                    f"# 图表：{Path(attach_path).name}",
                    "",
                    note,
                    "",
                    f"- 文件：{chart_path}",
                    f"- 要求：{task or '自动选择数值列'}",
                ]
            )
            return Artifact(
                title=f"图表：{Path(attach_path).stem}",
                text=text,
                skill="chart",
                mp_name=mp.name,
                assets=[str(chart_path)],
            )
        except Exception as exc:
            return Artifact(
                title=f"图表：{Path(attach_path).stem}",
                text=f"# 图表生成失败\n\n文件：{attach_path}\n\n{exc}",
                skill="chart",
                mp_name=mp.name,
                error=str(exc),
            )

    def _run_image(self, mp: MP, task: str) -> Artifact:
        try:
            path = media.generate_image(task, self.cfg)
            text = "\n".join(
                [
                    f"# 图片生成：{task[:40]}",
                    "",
                    f"![{task[:40]}]({path})",
                    "",
                    f"- 文件：{path}",
                    f"- 提示词：{task}",
                ]
            )
            return Artifact(
                title=f"图片：{task[:24]}",
                text=text,
                skill="image",
                mp_name=mp.name,
                assets=[str(path)],
            )
        except Exception as exc:
            return Artifact(
                title=f"图片：{task[:24]}",
                text=(
                    f"# 图片生成失败\n\n提示词：{task}\n\n{exc}\n\n"
                    "可在 config.json 的 skills.image 中配置 openai provider，"
                    "或检查网络是否能访问 Pollinations。"
                ),
                skill="image",
                mp_name=mp.name,
                error=str(exc),
            )

    def _run_vision(self, mp: MP, task: str, attach_path: str | Path | None) -> Artifact:
        if not attach_path:
            raise ValueError("图片阅读需要选择一张图片")
        try:
            text = media.read_image(attach_path, task, self.client, self.cfg)
            return Artifact(
                title=f"图片阅读：{Path(attach_path).name}",
                text=text,
                skill="vision",
                mp_name=mp.name,
                assets=[str(attach_path)],
            )
        except Exception as exc:
            return Artifact(
                title=f"图片阅读：{Path(attach_path).name}",
                text=f"# 图片阅读失败\n\n文件：{attach_path}\n\n{exc}",
                skill="vision",
                mp_name=mp.name,
                error=str(exc),
            )

    # ------------------------------------------------------------ 落盘
    def save_artifact(self, artifact: Artifact, mp: MP) -> None:
        out_dir = cfgmod.output_dir(self.cfg)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = f"{stamp}_{_slug(mp.name, 8)}_{artifact.skill}_{_slug(artifact.title, 20)}"
        md_path = out_dir / f"{base}.md"
        md_path.write_text(artifact.text, encoding="utf-8")
        artifact.md_path = md_path
        if self.cfg.get("skills", {}).get("auto_docx", True):
            docx_path = out_dir / f"{base}.docx"
            try:
                if write_docx(artifact.text, docx_path, artifact.title):
                    artifact.docx_path = docx_path
            except Exception as exc:  # 文档转换失败不影响 Markdown
                artifact.error = (artifact.error + f"；docx 导出失败：{exc}").strip("；")

    # ------------------------------------------------------------ 文档操作
    @staticmethod
    def list_outputs(cfg: dict[str, Any]) -> list[dict[str, Any]]:
        out_dir = cfgmod.output_dir(cfg)
        items = []
        for path in sorted(out_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
            if path.suffix.lower() not in (
                ".md",
                ".txt",
                ".docx",
                ".png",
                ".jpg",
                ".jpeg",
                ".svg",
                ".csv",
                ".xlsx",
            ):
                continue
            stat = path.stat()
            items.append(
                {
                    "name": path.name,
                    "path": path,
                    "size": stat.st_size,
                    "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)),
                    "kind": path.suffix.lstrip(".").upper(),
                }
            )
        return items

    @staticmethod
    def read_text_file(path: str | Path, limit: int = 8000) -> str:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(str(p))
        if p.suffix.lower() == ".docx":
            try:
                from docx import Document  # type: ignore
            except ImportError as exc:
                raise RuntimeError("读取 docx 需要 python-docx：pip install python-docx") from exc
            doc = Document(str(p))
            text = "\n".join(par.text for par in doc.paragraphs if par.text.strip())
            return text[:limit]
        if p.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore
            except ImportError as exc:
                raise RuntimeError("读取 PDF 需要 pypdf：pip install pypdf") from exc
            reader = PdfReader(str(p))
            pages = []
            for page in reader.pages[:60]:
                pages.append(page.extract_text() or "")
            return "\n\n".join(pages)[:limit]
        return p.read_text(encoding="utf-8", errors="ignore")[:limit]
