import os
import unittest
from unittest.mock import patch

import config as config_module
import main


class MainParseArgsTests(unittest.TestCase):
    def test_parses_hk_ticker_digits(self):
        topic, ticker = main._parse_args(["0700"])

        self.assertEqual(topic, "Investment committee review of 0700.HK")
        self.assertEqual(ticker, "0700.HK")

    def test_parses_hk_ticker_with_topic(self):
        topic, ticker = main._parse_args(["0700", "Tencent", "valuation"])

        self.assertEqual(topic, "Tencent valuation")
        self.assertEqual(ticker, "0700.HK")

    def test_parses_explicit_hk_suffix(self):
        topic, ticker = main._parse_args(["0700.HK"])

        self.assertEqual(topic, "Investment committee review of 0700.HK")
        self.assertEqual(ticker, "0700.HK")

    def test_keeps_us_tickers_unchanged(self):
        topic, ticker = main._parse_args(["NVDA"])

        self.assertEqual(topic, "Investment committee review of NVDA")
        self.assertEqual(ticker, "NVDA")

    def test_llm_preflight_string_includes_provider_details(self):
        preflight = config_module.format_llm_preflight()

        self.assertIn("provider=", preflight)
        self.assertIn("base_url=", preflight)
        self.assertIn("api_key_env=", preflight)

    def test_refresh_llm_runtime_environment_copies_active_key(self):
        with patch.dict(
            "os.environ",
            {
                config_module.get_settings().active_api_key_env: "deepseek-secret",
                "OPENAI_API_KEY": "stale-openai-secret",
            },
            clear=True,
        ):
            config_module.refresh_llm_runtime_environment()

            self.assertEqual(os.environ["OPENAI_API_KEY"], "deepseek-secret")


if __name__ == "__main__":
    unittest.main()
