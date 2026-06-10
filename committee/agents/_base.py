from typing import Any, Literal, TypedDict

from agents import Agent as SdkAgent
from agents import Runner

from committee.prompts import load, load_rendered
from config import HISTORY_WINDOW

Stance = Literal["BULL", "BEAR"]

COMMON_BACKGROUND_PREFIX = "【投资材料】以下是本次投资委员会的共同参考资料，双方均已获得，请据此构建论证：\n\n"


class ChatMessage(TypedDict):
    role: str
    content: str


class TranscriptTurn(TypedDict):
    speaker: str
    message: str


COT_FRAMEWORK = load("_cot_framework.md")

CYCLICAL_SEMICONDUCTOR_LENS = load("_cyclical_semiconductor_lens.md")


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
            COMMON_BACKGROUND_PREFIX + common_background.strip() + "\n\n"
        ) if common_background.strip() else ""
        side = "多头分析师（Bull Analyst，主张买入/增持）" if stance == "BULL" else "空头分析师（Bear Analyst，主张回避/减持）"
        opponent_side = "空头分析师" if stance == "BULL" else "多头分析师"
        thesis = "支持买入或增持该投资标的" if stance == "BULL" else "反对买入该投资标的或主张减持/回避"

        prompt_vars = dict(
            bg_block=_bg,
            common_block=_common,
            side=side,
            topic=topic,
            opponent_side=opponent_side,
            thesis=thesis,
            cot_framework=COT_FRAMEWORK,
            cyclical_lens=CYCLICAL_SEMICONDUCTOR_LENS,
        )
        self.opening_system = load_rendered("analyst_opening.md", **prompt_vars)
        self.debate_system = load_rendered("analyst_debate.md", **prompt_vars)
        self.closing_system = load_rendered("analyst_closing.md", **prompt_vars)

    def _stance_reminder(self) -> str:
        side = "多头分析师（Bull Analyst）" if self.stance == "BULL" else "空头分析师（Bear Analyst）"
        # Template ends with a blank-line separator before the opponent message; rebuild
        # it explicitly so end-of-file newline normalization cannot drop it.
        text = load_rendered("analyst_stance_reminder.md", side=side, topic=self.topic)
        return text.rstrip("\n") + "\n\n"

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
