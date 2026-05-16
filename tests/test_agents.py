import unittest

from agents import COT_FRAMEWORK, DebateAgent


class FakeMessage:
    def __init__(self, content: str):
        self.content = content


class FakeChoice:
    def __init__(self, content: str):
        self.message = FakeMessage(content)


class FakeResponse:
    def __init__(self, content: str):
        self.choices = [FakeChoice(content)]


class FakeCompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return FakeResponse(f"reply {len(self.calls)}")


class FakeClient:
    def __init__(self):
        self.chat = type("FakeChat", (), {"completions": FakeCompletions()})()


class DebateAgentTests(unittest.TestCase):
    def test_all_system_prompts_include_private_cot_framework(self):
        agent = DebateAgent("ChatGPT", "gpt-5.4-nano", FakeClient(), "FOR", "AI jobs")

        for system_prompt in [
            agent.opening_system,
            agent.debate_system,
            agent.closing_system,
        ]:
            self.assertIn(COT_FRAMEWORK, system_prompt)
            self.assertIn("不要输出推理过程", system_prompt)
            self.assertIn("只输出最终辩论发言", system_prompt)

    def test_rejects_invalid_stance(self):
        with self.assertRaisesRegex(ValueError, "stance must be"):
            DebateAgent("ChatGPT", "gpt-5.4-nano", FakeClient(), "MAYBE", "AI jobs")

    def test_open_uses_configured_model_and_records_reply(self):
        client = FakeClient()
        agent = DebateAgent("ChatGPT", "gpt-5.4-nano", client, "FOR", "AI jobs")

        reply = agent.open()

        self.assertEqual(reply, "reply 1")
        self.assertEqual(client.chat.completions.calls[0]["model"], "gpt-5.4-nano")
        self.assertEqual(agent.history, [{"role": "assistant", "content": "reply 1"}])

    def test_respond_includes_opponent_message_and_updates_history(self):
        client = FakeClient()
        agent = DebateAgent("DeepSeek", "deepseek-chat", client, "AGAINST", "AI jobs")

        reply = agent.respond("Opponent claim")

        self.assertEqual(reply, "reply 1")
        call = client.chat.completions.calls[0]
        self.assertEqual(call["model"], "deepseek-chat")
        self.assertIn("Opponent claim", call["messages"][-1]["content"])
        self.assertEqual(agent.history[-2]["role"], "user")
        self.assertEqual(agent.history[-1], {"role": "assistant", "content": "reply 1"})

    def test_close_uses_transcript_prompt_and_updates_history(self):
        client = FakeClient()
        agent = DebateAgent("ChatGPT", "gpt-5.4-nano", client, "FOR", "AI jobs")

        reply = agent.close("[ChatGPT]: opening")

        self.assertEqual(reply, "reply 1")
        call = client.chat.completions.calls[0]
        self.assertIn("[ChatGPT]: opening", call["messages"][-1]["content"])
        self.assertEqual(agent.history[-1], {"role": "assistant", "content": "reply 1"})


if __name__ == "__main__":
    unittest.main()
