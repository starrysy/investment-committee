import os
import unittest

from dotenv import load_dotenv
from openai import APIConnectionError, AuthenticationError, RateLimitError

import config as config_module
import workflow
from committee.agents import AnalystAgent

load_dotenv()


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise unittest.SkipTest(f"{name} is required for real API integration tests")
    return value


class RealAPIIntegrationTests(unittest.TestCase):
    def _run_real_call(self, agent: AnalystAgent) -> str:
        try:
            return agent.open()
        except (APIConnectionError, AuthenticationError, RateLimitError) as exc:
            raise unittest.SkipTest(f"Skipping real API integration test: {exc}") from exc

    def test_bull_analyst_makes_real_sdk_call(self):
        require_env(config_module.ACTIVE_API_KEY_ENV)
        config_module.refresh_llm_runtime_environment()
        agent = AnalystAgent(
            "Bull Analyst", workflow.BULL_MODEL_NAME, "BULL", "测试投资议题"
        )

        reply = self._run_real_call(agent)

        self.assertIsInstance(reply, str)
        self.assertTrue(reply.strip())

    def test_bear_analyst_makes_real_sdk_call(self):
        require_env(config_module.ACTIVE_API_KEY_ENV)
        config_module.refresh_llm_runtime_environment()
        agent = AnalystAgent(
            "Bear Analyst", workflow.BEAR_MODEL_NAME, "BEAR", "测试投资议题"
        )

        reply = self._run_real_call(agent)

        self.assertIsInstance(reply, str)
        self.assertTrue(reply.strip())


if __name__ == "__main__":
    unittest.main()
