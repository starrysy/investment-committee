import os
import unittest

from dotenv import load_dotenv
from openai import OpenAI

import debate
from agents import DebateAgent

load_dotenv()


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise unittest.SkipTest(f"{name} is required for real API integration tests")
    return value


class RealAPIIntegrationTests(unittest.TestCase):
    def test_openai_for_agent_makes_real_api_call(self):
        openai_client = OpenAI(api_key=require_env("OPENAI_API_KEY"))
        agent = DebateAgent("ChatGPT", debate.CHATGPT_MODEL, openai_client, "FOR", "测试辩题")

        reply = agent.open()

        self.assertIsInstance(reply, str)
        self.assertTrue(reply.strip())

    def test_deepseek_against_agent_makes_real_api_call(self):
        deepseek_client = OpenAI(
            api_key=require_env("DEEPSEEK_API_KEY"),
            base_url="https://api.deepseek.com",
        )
        agent = DebateAgent(
            "DeepSeek", debate.DEEPSEEK_MODEL, deepseek_client, "AGAINST", "测试辩题"
        )

        reply = agent.open()

        self.assertIsInstance(reply, str)
        self.assertTrue(reply.strip())


if __name__ == "__main__":
    unittest.main()
