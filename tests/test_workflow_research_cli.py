import unittest
from unittest.mock import patch

import workflow.research as research_module


class WorkflowResearchCliTests(unittest.TestCase):
    def test_parse_args_reads_ticker_and_flags(self):
        args = research_module._parse_args(["-u", "NVDA"])

        self.assertEqual(args.ticker, "NVDA")
        self.assertTrue(args.unconstrained)

    def test_main_delegates_to_research_phase(self):
        with (
            patch.object(research_module, "load_dotenv"),
            patch.object(research_module, "refresh_llm_runtime_environment"),
            patch.object(research_module, "ensure_active_llm_api_key"),
            patch.object(research_module, "run_research_phase", return_value=("", "", None)) as mock_run,
            patch.object(research_module, "Console"),
        ):
            exit_code = research_module.main(["NVDA"])

        self.assertEqual(exit_code, 0)
        mock_run.assert_called_once()
        call = mock_run.call_args.kwargs
        self.assertEqual(mock_run.call_args.args[0], "NVDA")
        self.assertFalse(call["unconstrained"])
        self.assertEqual(call["quant_model"], research_module.get_settings().quant_model)
        self.assertEqual(call["qual_model"], research_module.get_settings().qual_model)
        self.assertEqual(call["research_cache_dir_base"], research_module.get_settings().research_cache_dir)
        self.assertEqual(call["research_cache_mode"], research_module.get_settings().research_cache_mode)

    def test_main_loads_dotenv_with_override(self):
        with (
            patch.object(research_module, "load_dotenv") as mock_load_dotenv,
            patch.object(research_module, "refresh_llm_runtime_environment"),
            patch.object(research_module, "ensure_active_llm_api_key"),
            patch.object(research_module, "run_research_phase", return_value=("", "", None)),
            patch.object(research_module, "Console"),
        ):
            research_module.main(["NVDA"])

        mock_load_dotenv.assert_called_once_with(override=True)


if __name__ == "__main__":
    unittest.main()
