from typing import Any

from agents import Runner

from committee.agents._base import AnalystAgent


class BearAnalyst(AnalystAgent):
    def __init__(
        self,
        name: str,
        model: str,
        topic: str,
        background: str = "",
        common_background: str = "",
        runner: Any = Runner,
    ):
        super().__init__(name, model, "BEAR", topic, background, common_background, runner)
