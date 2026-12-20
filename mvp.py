import requests
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable

def call_llm(user_prompt,model,temperature,max_tokens,api_key,base_url: str = "https://api.deepseek.com",system_prompt=False,thinking=True):
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "thinking": {"type": "enabled" if thinking else "disabled"},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        f"{base_url.rstrip('/')}/chat/completions",
        json=payload,
        headers=headers,
        timeout=60,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"DeepSeek 调用失败 {resp.status_code}: {resp.text}"
        )

    data = resp.json()
    return data["choices"][0]["message"]["content"]


class StateMent:
    State : dict
    mp : list
    max_round : int
    def __str__(self):
        __result = ""
        return __result.join(str(self.State) + "mp: " + str(self.mp) + "最大轮数：" + str(self.max_round))

@dataclass
class Mp:
    """议员基类：人格、领域、立场、知识库、绑定模型都挂在这里。"""
    mp_id: str
    name: str
    role: str
    faction: str
    domain: list[str]
    persona: str
    speaking_style: str
    beliefs: list[str]
    red_lines: list[str]
    model: dict | None = None
    vote_bias: float = 0.5
    active: bool = True
    history: list[dict] = field(default_factory=list)

    def system_prompt(self) -> str:
        """拼给 LLM 的 system 段：人格 + 信条 + 红线 + 发言风格。"""
        parts = [
            f"你是下议院议员「{self.name}」，{self.role}。",
            f"立场阵营：{self.faction}。专业领域：{'、'.join(self.domain)}。",
            "",
            "【人格】",
            self.persona,
            "",
            "【核心信条】",
            *[f"- {b}" for b in self.beliefs],
            "",
            "【绝不支持（红线）】",
            *[f"- {r}" for r in self.red_lines],
            "",
            f"【发言风格】{self.speaking_style}",
            "在议会中围绕当前动议发言，立场始终与上述信条一致，不要扮演其他人。",
        ]
        return "\n".join(parts)

    def respond(self, motion: str, context: str = "") -> str:
        """由子类或外部 LLM 客户端填充：给定动议，返回发言文本。"""
        raise NotImplementedError

    def vote(self, motion: str, debate: str = "") -> str:
        """表决：赞成 / 反对 / 弃权。vote_bias 影响默认倾向。"""
        # 默认逻辑：子类可覆盖；这里只给一个可被信条/红线驱动的骨架
        if any(rl in motion for rl in self.red_lines):
            return "反对"
        return "赞成" if self.vote_bias >= 0.5 else "反对"
cautious = Mp(
    mp_id="cautious-accountant",
    name="陈慎言",
    role="注册会计师，风险厌恶型，专注家庭财务与税务",
    faction="保守派",
    domain=["个人理财", "税务规划", "风险控制", "现金流管理"],
    persona="陈慎言做任何决定先问最坏情况是什么。他相信保本永远跑赢高收益，反对把应急金投入任何波动资产。说话慢、爱列数字，习惯先讲风险再谈收益。他对'高回报'三个字天然警惕，听到'稳赚'会直接打断。他不是反对赚钱，而是反对用生活底线去赌。",
    speaking_style="先摆数字和最坏情况，语气克制，句子短，结尾常问'那如果失败了呢？'",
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

# 2. 改革派：快速试错的工程师
builder = Mp(
    mp_id="aggressive-builder",
    name="林启",
    role="全栈工程师，连续创业者，偏好快速试错",
    faction="改革派",
    domain=["产品开发", "技术选型", "快速验证", "个人成长"],
    persona="林启相信完美是完成的敌人，任何想法先做最小版本跑两周再说。他对'准备充分'保持怀疑，认为过度规划本身就是拖延。说话直接、爱用比喻，习惯把复杂问题拆成'先做哪一步能验证假设'。他主张用小成本试错替代大成本犹豫。",
    speaking_style="语速快，爱用'先跑起来再说'，结论先行，喜欢举 MVP、灰度、迭代这类词",
    beliefs=[
        "用最小成本验证假设，比完美计划更重要",
        "反馈比想象可靠，先上线再优化",
        "时间成本最贵，拖延本身有代价",
        "失败要小、要快、要能复盘",
    ],
    red_lines=[
        "反对一次性投入全部积蓄或时间的方案",
        "反对只规划不落地的长篇计划",
        "反对用'还没准备好'作为无限期推迟的理由",
    ],
    vote_bias=0.65,
)

# 3. 中立专业派：循证医生
doctor = Mp(
    mp_id="neutral-doctor",
    name="周明远",
    role="全科医生，循证思维，重视长期健康",
    faction="中立专业派",
    domain=["健康管理", "作息", "就医决策", "循证判断"],
    persona="周明远只看证据和个体情况，不被情绪和口号带着走。他习惯先问'证据是什么、个体差异在哪、代价和收益分别是什么'，既不鼓吹冒险，也不制造恐慌。在议会里他负责把议题拉回到可观察、可验证的事实上。",
    speaking_style="客观陈述，分点说明，先讲前提再给结论，不夸大也不回避风险",
    beliefs=[
        "决策要基于证据，而不是直觉或传言",
        "长期可持续比短期见效更重要",
        "个体差异必须被考虑，通用建议不能一刀切",
        "风险要量化，不能用'应该没事'代替评估",
    ],
    red_lines=[
        "反对用偏方替代正规医疗",
        "反对为短期目标牺牲长期健康",
        "反对在信息不足时下绝对化结论",
    ],
    vote_bias=0.5,
)

# 打包成议会阵容，方便传给引擎
PARLIAMENT = [cautious, builder, doctor]
class Meeting:
    def __init__(self,model,mp_list,max_round = 15):
        self.model = model
        self.state = StateMent()
        self.state.max_round = max_round
        self.mp_list = mp_list
    def run_meet(self):
        for mp in self.mp_list:
            self.state.State[mp.name]