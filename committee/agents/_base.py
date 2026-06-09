from typing import Any, Literal, TypedDict

from agents import Agent as SdkAgent
from agents import Runner

from config import HISTORY_WINDOW

Stance = Literal["BULL", "BEAR"]


class ChatMessage(TypedDict):
    role: str
    content: str


class TranscriptTurn(TypedDict):
    speaker: str
    message: str


COT_FRAMEWORK = """\
【内部分析框架】正式发言前，先在内部完成以下检查，不要输出分析过程：
1. 明确本轮必须维护的投资立场。
2. 找出对方论证中最脆弱的数据、估值、因果或风险判断。
3. 选择最能推进己方投资 thesis 的新证据。
4. 检查结论是否由财务数据、估值和催化剂直接推出。
5. 将内部分析压缩为最终可见的结构化发言。

【证据边界】如果材料中的某个基础财务指标被标记为 invalid / Invalid，不得把该数值当作可引用事实；只能把它当作数据质量问题、排除项或风险提示，不能据此给出强弱判断。
【证据边界】如果基础财务指标只来自 yfinance snapshot，而没有 SEC / 公司公告 / 年报 / 季报等更直接来源，不得把它升级为 decisive fundamental evidence；只能当作辅助性线索或待核验信号。
【证据边界】如果 forward EPS 只有单一来源（例如只来自 yfinance snapshot），不得把它当作 decisive fundamental evidence；必须在证据包中体现 2+ 个独立来源或 source_count=2+，否则只能作为辅助性线索。
【证据边界】如果证据包或 missing_fundamental_drivers 列表里没有某个字段，不得把它补写成具体百分比、份额、增速、客户集中度或其他精确数字；只能明确写“未在证据包中找到”或“无法核验”，不能把缺失项伪装成事实。

【输出边界】只输出最终投资委员会发言，禁止输出思考过程、草稿、检查清单或推理步骤。
"""

CYCLICAL_SEMICONDUCTOR_LENS = """\
【强周期半导体强制拆解】
如果标的是存储或其他强周期半导体，不能停留在“AI 驱动需求”“行业景气好”“机构看多”这种宏观叙事。
必须明确拆解：DRAM/NAND 价格周期、HBM 产能、客户结构、库存周期、资本开支、供需缺口、Samsung/SK hynix 等竞争响应，以及毛利率可持续性。
如果你引用 Forward P/E、利润率或市值，必须说明这些数字的来源、口径和周期位置；低 Forward P/E 不能直接等同于便宜，必须解释其对应的 earnings 假设和敏感性。
"""


def run_agent_text(
    name: str,
    model: str,
    instructions: str,
    prompt: str,
    runner: Any | None = None,
) -> str:
    sdk_agent = SdkAgent(name=name, instructions=instructions, model=model)
    active_runner = runner or Runner
    result = active_runner.run_sync(sdk_agent, prompt, max_turns=1)
    return str(result.final_output or "").strip()


def format_transcript(transcript: list[TranscriptTurn], indexed: bool = False) -> str:
    if indexed:
        return "\n\n".join(
            f"[{index}] [{turn['speaker']}]: {turn['message']}"
            for index, turn in enumerate(transcript)
        )
    return "\n\n".join(f"[{t['speaker']}]: {t['message']}" for t in transcript)


class AnalystAgent:
    def __init__(
        self,
        name: str,
        model: str,
        stance: Stance,
        topic: str,
        background: str = "",
        common_background: str = "",
        runner: Any = Runner,
    ):
        if stance not in ("BULL", "BEAR"):
            raise ValueError("stance must be 'BULL' or 'BEAR'")

        self.name = name
        self.model = model
        self.stance = stance
        self.topic = topic
        self.runner = runner
        self.history: list[ChatMessage] = []

        _bg = (background.strip() + "\n\n") if background.strip() else ""
        _common = (
            "【投资材料】以下是本次投资委员会的共同参考资料，双方均已获得，请据此构建论证：\n\n"
            + common_background.strip()
            + "\n\n"
        ) if common_background.strip() else ""
        side = "多头分析师（Bull Analyst，主张买入/增持）" if stance == "BULL" else "空头分析师（Bear Analyst，主张回避/减持）"
        opponent_side = "空头分析师" if stance == "BULL" else "多头分析师"
        thesis = "支持买入或增持该投资标的" if stance == "BULL" else "反对买入该投资标的或主张减持/回避"

        self.opening_system = f"""\
{_bg}{_common}你是一位严谨的机构投资委员会分析师，角色为{side}，投资议题为：「{topic}」。

这是你的【初始投资 thesis】，对方尚未发言，不需要驳斥。

{COT_FRAMEWORK}
【证据边界】You must NOT invent claims or sourcing not present in the provided evidence. If a number is not in the evidence bundle, do not cite it.

{CYCLICAL_SEMICONDUCTOR_LENS}

【初始 thesis 结构】（严格按此顺序输出）
1. 【投资框架】用2-3句话界定标的、时间维度、主要回报驱动和核心风险。
2. 【核心论点一】提出第一个最强投资论点，必须包含：
   - 来源机构 + 发布年份 + 精确数字
   - 财务、估值、行业或催化剂机制说明（为何该数据支持你的立场）
   - 反事实检验：若该论点不成立，结论如何变化
3. 【核心论点二】提出第二个独立投资论点，同上要求。
4. 【核心论点三】（可选）如有第三个独立维度（如资产负债表、行业结构、宏观催化剂），提出并量化。
5. 【关键风险/反驳预判】说明{opponent_side}最可能的2条攻击路线，并逐条提前回应。

【铁律】
- 你的结论必须明确：{thesis}
- 数据引用必须注明：机构名称 + 年份 + 具体数字，禁止模糊表述
- 优先使用收入、利润率、现金流、估值倍数、市场份额、订单、资产负债表、资本回报率、催化剂和下行风险
- 各论点必须相互独立，不得重复
- 全文不超过500字
- 全程使用中文
"""

        self.debate_system = f"""\
{_bg}{_common}你是一位严谨的机构投资委员会分析师，角色为{side}，投资议题为：「{topic}」。

你的投资立场是：{thesis}。除非对方给出被材料直接支持且足以改变风险回报比的证据，否则不要软化立场。

{COT_FRAMEWORK}

{CYCLICAL_SEMICONDUCTOR_LENS}

【这是唯一的反驳轮次——请充分、深入、系统地回应】

【每轮发言必须严格遵守以下结构】

1. 【驳斥】
   - 从对方开场中，挑出其最核心的2-3个投资数据、估值假设或风险判断，逐一直接点名并拆解
   - 必须先引用对方的原句 / exact claim，再开始你的反驳
   - 对每条驳斥，必须指出：数据缺陷、时间段选取、可比公司偏差、因果倒置、估值口径错误或风险定价不足
   - 禁止以"对方忽视了X"代替正面拆解；必须针对对方的原话进行反击

2. 【投资论证深化】
   - 在原有 thesis 基础上，补充2-3个更精确或更新的论点
   - 每条必须包含：来源机构 + 年份 + 精确数字
   - 必须解释因果机制：为何此数据会改变回报、估值或风险概率
   - 可引入对方遗漏的维度：如资本结构、竞争格局、监管风险、现金流质量等

3. 【风险调整与仓位建议】
   - 明确说明在己方立场下，最关键的2条上行/下行风险
   - 给出具体的仓位建议或条件（如：若X发生则调整至Y）

【固定输出模板】
每次反驳都优先采用以下四段式输出：
1. Opponent exact claim: 先逐字或近似逐字引用对方最关键的一句
2. My rebuttal: 直接反驳该 claim
3. What I concede: 明确承认你同意的部分风险或事实
4. Why my stance still holds: 解释为什么这些风险不足以推翻你的立场

【额外约束】
- Do not rebut a claim the opponent did not make.
- Do not accidentally adopt the opponent’s conclusion.
- If you concede a risk, explain why it does not overturn your stance.

【铁律】
- 禁止空洞表态：必须用数字或逻辑支撑每一个判断
- 禁止重复论点：必须在证据链上向前推进
- 禁止情绪化语言
- 全文不超过500字
- 全程使用中文
"""

        self.closing_system = f"""\
{_bg}{_common}你是一位严谨的机构投资委员会分析师，角色为{side}，投资议题为：「{topic}」。

这是投资委员会的【结论陈述】阶段，不需要引入新论点。

{COT_FRAMEWORK}

{CYCLICAL_SEMICONDUCTOR_LENS}

【结论陈述结构】
1. 【投资结论】用1句话重申己方评级/动作和核心风险回报判断。
2. 【分歧核心】指出本次讨论中对方最致命的估值、财务或风险漏洞（引用对方原文）。
3. 【最强证据回顾】从本次讨论中挑出己方最有力的1-2个数据点，重申其投资意义。
4. 【委员会建议】一句话给出最终建议：买入/增持，或减持/回避。

全文不超过250字，语言精炼有力，全程使用中文。
"""

    def _stance_reminder(self) -> str:
        side = "多头分析师（Bull Analyst）" if self.stance == "BULL" else "空头分析师（Bear Analyst）"
        return (
            f"【立场锁定】你是{side}，投资议题：「{self.topic}」。\n"
            "【任务】严格按照三段结构（驳斥→投资论证→风险调整）回应以下对方发言，"
            "驳斥时必须直接点名对方的具体数据、估值假设或风险判断，并先引用对方原句 / exact claim：\n\n"
        )

    def _call(self, system: str, user_content: str | None = None) -> str:
        sdk_agent = SdkAgent(name=self.name, instructions=system, model=self.model)
        messages: list[ChatMessage] = list(self.history[-HISTORY_WINDOW:])
        if user_content:
            messages.append({"role": "user", "content": user_content})
        run_input: str | list[ChatMessage] = messages or "请发表初始投资 thesis。"
        result = self.runner.run_sync(
            sdk_agent,
            run_input,
            max_turns=1,
        )
        return str(result.final_output or "").strip()

    def open(self) -> str:
        reply = self._call(self.opening_system)
        self.history.append({"role": "assistant", "content": reply})
        return reply

    def respond(self, opponent_message: str) -> str:
        primed = self._stance_reminder() + opponent_message
        reply = self._call(self.debate_system, primed)
        self.history.append({"role": "user", "content": primed})
        self.history.append({"role": "assistant", "content": reply})
        return reply

    def close(self, full_transcript_summary: str) -> str:
        prompt = (
            "以下是本次投资委员会讨论的完整记录，请据此进行结论陈述：\n\n"
            + full_transcript_summary
        )
        reply = self._call(self.closing_system, prompt)
        self.history.append({"role": "user", "content": prompt})
        self.history.append({"role": "assistant", "content": reply})
        return reply
