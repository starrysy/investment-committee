import unittest

import config as config_module
from committee.portfolio_policy_render import build_portfolio_policy_summary


class ExecutionConfigTests(unittest.TestCase):
    def test_execution_config_loaded_from_settings(self):
        execution = config_module.get_settings().execution_config

        self.assertEqual(execution["broker"], "Trading212")
        self.assertTrue(execution["fractional_shares_allowed"])
        self.assertFalse(execution["whole_share_only_mode"])
        self.assertEqual(execution["min_order_value_gbp"], 1)
        self.assertTrue(execution["allow_stocks"])
        self.assertTrue(execution["allow_etfs"])
        self.assertFalse(execution["allow_options"])
        self.assertFalse(execution["allow_cfd"])
        self.assertFalse(execution["allow_leverage"])
        self.assertFalse(execution["allow_shorting"])

    def test_execution_minimum_order_helper_blocks_small_orders(self):
        execution = {"min_order_value_gbp": 10}

        self.assertFalse(config_module.execution_order_meets_minimum(9.99, execution))
        self.assertTrue(config_module.execution_order_meets_minimum(10, execution))
        self.assertTrue(config_module.execution_order_meets_minimum("10.01", execution))

    def test_personal_policy_mentions_fractional_shares(self):
        self.assertIn("### Execution Constraints", config_module.get_settings().personal_policy_context)
        self.assertIn("Fractional shares allowed: Yes", config_module.get_settings().personal_policy_context)
        self.assertIn("Executable sizing basis: max notional", config_module.get_settings().personal_policy_context)
        self.assertIn("Broker: Trading212", config_module.get_settings().personal_policy_context)
        self.assertIn(
            "below this, the action must be DO_NOT_BUY",
            config_module.get_settings().personal_policy_context,
        )
        self.assertIn(
            "Options are disallowed: do not recommend calls, puts, or option spreads.",
            config_module.get_settings().personal_policy_context,
        )

    def test_personal_policy_mentions_whole_share_only_mode_when_fractional_shares_are_disabled(self):
        summary = build_portfolio_policy_summary(
            [],
            {
                "profile": {},
                "portfolio_scope": {},
                "risk_limits": {},
                "behaviour_rules": {},
            },
            {
                "broker": "Trading212",
                "fractional_shares_allowed": False,
                "whole_share_only_mode": True,
                "min_order_value_gbp": 1,
                "allow_stocks": True,
                "allow_etfs": True,
                "allow_options": False,
                "allow_cfd": False,
                "allow_leverage": False,
                "allow_shorting": False,
            },
        )

        self.assertIn("Fractional shares allowed: No", summary)
        self.assertIn("Whole-share only mode: Yes", summary)
        self.assertIn("Whole-share affordability check: active when fractional shares are disabled", summary)

    def test_personal_policy_classifies_rules_into_hard_soft_behavioural_sections(self):
        summary = build_portfolio_policy_summary(
            [],
            {
                "profile": {},
                "portfolio_scope": {
                    "scope": "declared_positions_only",
                    "cash_included": False,
                    "total_portfolio_value_known": False,
                    "accounts_included": ["GIA"],
                },
                "risk_limits": {
                    "max_single_stock_pct": 5.0,
                    "max_initial_new_position_pct": 1.0,
                    "max_sector_semiconductor_pct": 15.0,
                    "max_ai_related_pct": 25.0,
                    "max_single_trade_loss_gbp": "£100",
                },
                "behaviour_rules": {
                    "no_chase_after_20pct_1m_run": True,
                    "require_earnings_check_before_buying_cyclicals": True,
                    "prefer_staggered_entries": True,
                    "avoid_buying_if_thesis_depends_only_on_momentum": True,
                },
            },
            {
                "broker": "Trading212",
                "fractional_shares_allowed": True,
                "whole_share_only_mode": False,
                "min_order_value_gbp": 1,
                "allow_stocks": True,
                "allow_etfs": True,
                "allow_options": False,
                "allow_cfd": False,
                "allow_leverage": False,
                "allow_shorting": False,
            },
        )

        self.assertIn("### Policy Rule Classification", summary)
        self.assertIn("#### Hard rules", summary)
        self.assertIn("Max single stock weight: 5.0%", summary)
        self.assertIn("Broker minimum order: £1", summary)
        self.assertIn("#### Soft rules", summary)
        self.assertIn(
            "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known.",
            summary,
        )
        self.assertIn("Valuation uncertainty should soften confidence", summary)
        self.assertIn("#### Behavioural rules", summary)
        self.assertIn("No chase after 20% one-month run.", summary)
        self.assertIn("Avoid momentum-only buys.", summary)
        self.assertIn("### Policy Gates (pre-Chair)", summary)
        self.assertIn("Active Constraints are standing rules", summary)
        self.assertIn(
            "Triggered Warnings are runtime warnings for a specific action; the static snapshot below only lists scope-based warnings.",
            summary,
        )
        self.assertIn("Blocking Gates are only the rules that directly prevent the action", summary)
        self.assertIn("### Gate Evaluation", summary)
        self.assertIn("#### Active Constraints", summary)
        self.assertIn("options are disallowed", summary)
        self.assertIn("#### Triggered Warnings", summary)
        self.assertIn(
            "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known.",
            summary,
        )
        self.assertNotIn("cooling-off warning", summary)
        self.assertIn("#### Blocking Gates", summary)
        self.assertIn("None currently blocking", summary)


if __name__ == "__main__":
    unittest.main()
