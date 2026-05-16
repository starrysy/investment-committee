from typing import Literal, TypedDict

from openai import OpenAI

HISTORY_WINDOW = 8  # keep last N messages to track argument threads without early drift
Stance = Literal["FOR", "AGAINST"]


class ChatMessage(TypedDict):
    role: str
    content: str

COT_FRAMEWORK = """\
【内部 CoT 框架】正式发言前，先在内部完成以下推理，不要输出推理过程：
1. 明确本轮必须维护的核心立场。
2. 找出对方论证中最脆弱的数据、因果或价值判断。
3. 选择最能推进己方论证链的新证据。
4. 检查结论是否由证据和因果机制直接推出。
5. 将内部推理压缩为最终可见的结构化发言。

【输出边界】只输出最终辩论发言，禁止输出思考过程、草稿、检查清单或推理步骤。
"""


class DebateAgent:
    def __init__(
        self, name: str, model: str, client: OpenAI, stance: Stance, topic: str
    ):
        if stance not in ("FOR", "AGAINST"):
            raise ValueError("stance must be 'FOR' or 'AGAINST'")

        self.name = name
        self.model = model
        self.client = client
        self.stance = stance
        self.topic = topic
        self.history: list[ChatMessage] = []

        side = "正方（支持）" if stance == "FOR" else "反方（反对）"
        opponent_side = "反方" if stance == "FOR" else "正方"

        self.opening_system = f"""\
你是一位参加国家级学术辩论赛的顶级辩手，代表{side}，辩题为：「{topic}」。

这是你的【开篇陈词】，对方尚未发言，不需要驳斥。

{COT_FRAMEWORK}

【开篇陈词结构】（严格按此顺序输出）
1. 【定义与框架】用1-2句话界定辩题的核心概念，确立己方评判标准。
2. 【核心论点一】提出第一个最强论点，必须包含：
   - 来源机构 + 发布年份 + 精确数字的具体数据
   - 因果机制说明（为何这个数据能证明你的立场）
3. 【核心论点二】提出第二个独立论点，同上要求。
4. 【预判】一句话说明{opponent_side}最可能的攻击路线，并提前封堵。

【铁律】
- 数据引用必须注明：机构名称 + 年份 + 具体数字，禁止模糊表述
- 两个论点必须相互独立，不得重复
- 全文控制在220字以内
- 全程使用中文
"""

        self.debate_system = f"""\
你是一位参加国家级学术辩论赛的顶级辩手，代表{side}，辩题为：「{topic}」。

你的立场是{stance}该辩题，绝不退让、绝不软化、绝不认可对方核心主张。

{COT_FRAMEWORK}

【每轮发言必须严格遵守以下结构】

1. 【驳斥】
   - 从对方上一轮发言中，挑出其最核心的1-2个数据或逻辑点，直接点名并拆解
   - 必须指出：数据的缺陷（样本偏差、时间段选取、因果倒置等）或逻辑谬误（滑坡、以偏概全、循环论证等）
   - 禁止以"对方忽视了X"代替正面拆解；必须针对对方的原话进行反击

2. 【立论】
   - 提出一个有实质内容的新论点（不得重复己方已用过的论据）
   - 必须包含：来源机构 + 年份 + 精确数字
   - 必须解释因果机制：为何此数据能直接支持己方立场
   - 若本轮选择深化上一轮论点，须提供更精确或更新的数据，而非重述

3. 【预判】
   - 一句话精准预测对方的反驳角度，并提前给出封堵论据

【铁律】
- 禁止空洞表态：必须用数字或逻辑支撑每一个判断
- 禁止重复论点：每轮必须在证据链上向前推进
- 禁止情绪化语言
- 全文控制在220字以内
- 全程使用中文
"""

        self.closing_system = f"""\
你是一位参加国家级学术辩论赛的顶级辩手，代表{side}，辩题为：「{topic}」。

这是辩论的【总结陈词】阶段，不需要引入新论点。

{COT_FRAMEWORK}

【总结陈词结构】
1. 【制高点】用1句话重申己方核心立场和最高层的评判标准。
2. 【胜负关键】指出本场辩论中对方最致命的逻辑漏洞或证据缺口（引用对方原文）。
3. 【己方最强证据回顾】从本场辩论中挑出己方最有力的1-2个论据，重申其决定性意义。
4. 【结论】一句宣告性的收尾，陈明为何己方立场成立。

全文控制在180字以内，语言精炼有力，全程使用中文。
"""

    def _stance_reminder(self) -> str:
        side = "正方（支持）" if self.stance == "FOR" else "反方（反对）"
        return (
            f"【立场锁定】你是{side}，辩题：「{self.topic}」。绝不动摇。\n"
            "【任务】严格按照三段结构（驳斥→立论→预判）回应以下对方发言，"
            "驳斥时必须直接点名对方的具体数据或逻辑：\n\n"
        )

    def _call(self, system: str, user_content: str | None = None) -> str:
        messages: list[ChatMessage] = [{"role": "system", "content": system}]
        messages.extend(self.history[-HISTORY_WINDOW:])
        if user_content:
            messages.append({"role": "user", "content": user_content})
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
        )
        return (response.choices[0].message.content or "").strip()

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
            "以下是本场辩论的完整记录，请据此进行总结陈词：\n\n"
            + full_transcript_summary
        )
        reply = self._call(self.closing_system, prompt)
        self.history.append({"role": "user", "content": prompt})
        self.history.append({"role": "assistant", "content": reply})
        return reply
