from committee.agents._base import AnalystAgent
from committee.agents.llm import DEFAULT_RUNNER, LLMRunner


class BullAnalyst(AnalystAgent):
    def __init__(
        self,
        name: str,
        model: str,
        topic: str,
        background: str = "",
        common_background: str = "",
        runner: LLMRunner = DEFAULT_RUNNER,
    ):
        super().__init__(name, model, "BULL", topic, background, common_background, runner)
