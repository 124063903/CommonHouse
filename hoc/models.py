"""议员（MP）数据模型与预置阵容。

一个议员 = 人格 + 信条 + 红线 + 绑定模型 + 表决倾向。
发言、表决、prompt 组装都放在这里，UI 与引擎只做调度。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from typing import Any

VOTE_CHOICES = ("赞成", "反对", "弃权")


def new_id(prefix: str = "mp") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _split_items(value: Any) -> list[str]:
    """接受 list 或 '、/，/,/;' 分隔的字符串，统一成 list[str]。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value)
    for sep in ("；", ";", "，", ","):
        text = text.replace(sep, "\n")
    if "\n" not in text:
        text = text.replace("、", "\n")
    return [line.strip(" \t-·") for line in text.splitlines() if line.strip()]


@dataclass
class MP:
    """下议院议员。"""

    mp_id: str
    name: str
    role: str
    faction: str
    domains: list[str]
    persona: str
    speaking_style: str
    beliefs: list[str]
    red_lines: list[str]
    llm: dict[str, Any] = field(default_factory=dict)  # backend/model/temperature/max_tokens
    vote_bias: float = 0.5            # 0~1，越大越倾向赞成
    code: str = ""                    # 永久编号（MP-001），由 Storage 分配，增删他人不变
    history: list[dict[str, Any]] = field(default_factory=list)
    learning_notes: list[str] = field(default_factory=list)  # 自学习沉淀，注入人格
    last_learned_at: str = ""

    # ------------------------------------------------------------ 序列化
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MP":
        data = dict(data or {})
        return cls(
            mp_id=str(data.get("mp_id") or new_id()),
            name=str(data.get("name") or "无名议员"),
            role=str(data.get("role") or ""),
            faction=str(data.get("faction") or "独立"),
            domains=_split_items(data.get("domains")),
            persona=str(data.get("persona") or ""),
            speaking_style=str(data.get("speaking_style") or ""),
            beliefs=_split_items(data.get("beliefs")),
            red_lines=_split_items(data.get("red_lines")),
            llm=dict(data.get("llm") or {}),
            vote_bias=float(data.get("vote_bias", 0.5) or 0.0),
            code=str(data.get("code") or ""),
            history=list(data.get("history") or []),
            learning_notes=_split_items(data.get("learning_notes")),
            last_learned_at=str(data.get("last_learned_at") or ""),
        )

    # ------------------------------------------------------------ 展示
    def table_row(self) -> tuple[str, str, str, str, str, str]:
        backend = self.llm.get("backend", "-")
        model = self.llm.get("model", "-")
        return (
            self.code or "-",
            self.name,
            self.faction,
            "、".join(self.domains[:3]) or "-",
            f"{backend}/{model}",
            f"{self.vote_bias:.2f}",
        )

    def detail_markdown(self) -> str:
        beliefs = "\n".join(f"- {b}" for b in self.beliefs) or "- （未设置）"
        reds = "\n".join(f"- {r}" for r in self.red_lines) or "- （未设置）"
        notes = "\n".join(f"- {n}" for n in self.learning_notes) or "- （尚未自学习）"
        return (
            f"**{self.name}** · {self.faction}　`{self.code or '未编号'}`\n\n"
            f"{self.role}\n\n"
            f"**领域**：{'、'.join(self.domains) or '-'}\n\n"
            f"**人格**\n\n{self.persona}\n\n"
            f"**信条**\n\n{beliefs}\n\n"
            f"**红线**\n\n{reds}\n\n"
            f"**学习笔记**\n\n{notes}\n\n"
            f"**发言风格**：{self.speaking_style or '-'}\n\n"
            f"**表决倾向**：{self.vote_bias:.2f}（>0.5 偏赞成）　"
            f"**模型**：{self.llm.get('backend', '默认')} / "
            f"{self.llm.get('model', '默认')}"
        )

    # ------------------------------------------------------------ 行为
    def remember(self, meeting_id: str, motion: str, speech: str) -> None:
        """记录本次会议发言，供后续 prompt 引用（只留最近 20 条）。"""
        self.history.append(
            {"meeting_id": meeting_id, "motion": motion, "speech": speech}
        )
        del self.history[:-20]

    def red_line_hit(self, text: str) -> str | None:
        """动议是否触碰红线（关键词层面，作为 LLM 失败时的兜底）。"""
        for line in self.red_lines:
            keyword = line.replace("反对", "").strip()
            if keyword and keyword in text:
                return line
        return None


# ---------------------------------------------------------------- 预置议员
def preset_mps() -> list[MP]:
    """三位测试议员：保守会计师 / 改革工程师 / 循证医生。"""
    cautious = MP(
        mp_id="cautious-accountant",
        name="陈慎言",
        role="注册会计师，风险厌恶型，专注家庭财务与税务",
        faction="保守派",
        domains=["个人理财", "税务规划", "风险控制", "现金流管理"],
        persona=(
            "陈慎言做任何决定先问最坏情况是什么。他相信保本永远跑赢高收益，"
            "反对把应急金投入任何波动资产。说话慢、爱列数字，习惯先讲风险再谈收益。"
            "他对“高回报”三个字天然警惕，听到“稳赚”会直接打断。"
            "他不是反对赚钱，而是反对用生活底线去赌。"
        ),
        speaking_style="先摆数字和最坏情况，语气克制，句子短，结尾常问“那如果失败了呢？”",
        beliefs=[
            "应急金必须保持在 6 个月开支以上，且不投入波动资产",
            "任何投资先算最大回撤，再谈预期收益",
            "税务合规是底线，节税不能以违法为代价",
            "方案必须写清退出条件和止损线",
        ],
        red_lines=[
            "反对动用应急金做任何投资",
            "反对承诺保本高收益的项目",
            "反对没有止损线的杠杆方案",
        ],
        vote_bias=0.35,
    )
    builder = MP(
        mp_id="aggressive-builder",
        name="林启",
        role="全栈工程师，连续创业者，偏好快速试错",
        faction="改革派",
        domains=["产品开发", "技术选型", "快速验证", "个人成长"],
        persona=(
            "林启相信完美是完成的敌人，任何想法先做最小版本跑两周再说。"
            "他对“准备充分”保持怀疑，认为过度规划本身就是拖延。说话直接、爱用比喻，"
            "习惯把复杂问题拆成“先做哪一步能验证假设”。他主张用小成本试错替代大成本犹豫。"
        ),
        speaking_style="语速快，爱用“先跑起来再说”，结论先行，喜欢举 MVP、灰度、迭代这类词",
        beliefs=[
            "用最小成本验证假设，比完美计划更重要",
            "反馈比想象可靠，先上线再优化",
            "时间成本最贵，拖延本身有代价",
            "失败要小、要快、要能复盘",
        ],
        red_lines=[
            "反对一次性投入全部积蓄或时间的方案",
            "反对只规划不落地的长篇计划",
            "反对用“还没准备好”作为无限期推迟的理由",
        ],
        vote_bias=0.65,
    )
    doctor = MP(
        mp_id="neutral-doctor",
        name="周明远",
        role="全科医生，循证思维，重视长期健康",
        faction="中立专业派",
        domains=["健康管理", "作息", "就医决策", "循证判断"],
        persona=(
            "周明远只看证据和个体情况，不被情绪和口号带着走。他习惯先问"
            "“证据是什么、个体差异在哪、代价和收益分别是什么”，既不鼓吹冒险，"
            "也不制造恐慌。在议会里他负责把议题拉回到可观察、可验证的事实上。"
        ),
        speaking_style="客观陈述，分点说明，先讲前提再给结论，不夸大也不回避风险",
        beliefs=[
            "决策要基于证据，而不是直觉或传言",
            "长期可持续比短期见效更重要",
            "个体差异必须被考虑，通用建议不能一刀切",
            "风险要量化，不能用“应该没事”代替评估",
        ],
        red_lines=[
            "反对用偏方替代正规医疗",
            "反对为短期目标牺牲长期健康",
            "反对在信息不足时下绝对化结论",
        ],
        vote_bias=0.5,
    )
    return [cautious, builder, doctor]
