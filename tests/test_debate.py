import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import debate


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
    def __init__(self, content: str):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return FakeResponse(self.content)


class FakeClient:
    def __init__(self, content: str):
        self.chat = type("FakeChat", (), {"completions": FakeCompletions(content)})()


class DebateTests(unittest.TestCase):
    def test_build_clients_creates_openai_and_deepseek_clients(self):
        created_clients = []

        def fake_openai(**kwargs):
            created_clients.append(kwargs)
            return {"client_kwargs": kwargs}

        env = {
            "OPENAI_API_KEY": "openai-key",
            "DEEPSEEK_API_KEY": "deepseek-key",
        }

        with patch.dict("os.environ", env, clear=True):
            with patch.object(debate, "OpenAI", side_effect=fake_openai):
                openai_client, deepseek_client = debate.build_clients()

        self.assertEqual(openai_client, {"client_kwargs": {"api_key": "openai-key"}})
        self.assertEqual(
            deepseek_client,
            {
                "client_kwargs": {
                    "api_key": "deepseek-key",
                    "base_url": "https://api.deepseek.com",
                }
            },
        )
        self.assertEqual(
            created_clients,
            [
                {"api_key": "openai-key"},
                {"api_key": "deepseek-key", "base_url": "https://api.deepseek.com"},
            ],
        )

    def test_for_position_model_is_fastest_gpt_5_suite_model(self):
        self.assertEqual(debate.CHATGPT_MODEL, "gpt-5.4-nano")

    def test_should_continue_parses_moderator_json(self):
        client = FakeClient('{"continue": false, "reason": "repetitive"}')
        last_two = [
            {"speaker": "ChatGPT", "message": "First claim"},
            {"speaker": "DeepSeek", "message": "Second claim"},
        ]

        keep_going, reason = debate.should_continue("AI jobs", last_two, client)

        self.assertFalse(keep_going)
        self.assertEqual(reason, "repetitive")
        call = client.chat.completions.calls[0]
        self.assertEqual(call["model"], debate.MODERATOR_MODEL)
        self.assertEqual(call["response_format"], {"type": "json_object"})

    def test_should_continue_defaults_to_continue_when_fields_missing(self):
        client = FakeClient("{}")

        keep_going, reason = debate.should_continue("AI jobs", [], client)

        self.assertTrue(keep_going)
        self.assertEqual(reason, "")

    def test_judge_debate_uses_judge_model_and_returns_stripped_text(self):
        client = FakeClient("  verdict text  ")
        transcript = [{"speaker": "ChatGPT", "message": "Opening"}]

        verdict = debate.judge_debate("AI jobs", transcript, client)

        self.assertEqual(verdict, "verdict text")
        call = client.chat.completions.calls[0]
        self.assertEqual(call["model"], debate.JUDGE_MODEL)
        self.assertIn("AI jobs", call["messages"][0]["content"])
        self.assertIn("[ChatGPT]: Opening", call["messages"][0]["content"])

    def test_save_results_writes_markdown_file(self):
        started_at = datetime(2026, 5, 16, 12, 30, 45)
        transcript = [{"speaker": "ChatGPT", "message": "Opening"}]

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(debate, "RESULTS_DIR", Path(tmpdir)):
                with patch.object(debate.console, "print"):
                    debate.save_results("AI jobs", transcript, "Verdict", started_at)

            path = Path(tmpdir) / "20260516_123045.md"
            content = path.read_text(encoding="utf-8")

        self.assertIn("# 辩论记录", content)
        self.assertIn("**主题：** AI jobs", content)
        self.assertIn("### ChatGPT", content)
        self.assertIn("Opening", content)
        self.assertIn("Verdict", content)


if __name__ == "__main__":
    unittest.main()
