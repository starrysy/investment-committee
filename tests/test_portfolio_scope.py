import unittest

import config as config_module
from committee.portfolio_policy_render import build_portfolio_policy_summary


class PortfolioScopeConfigTests(unittest.TestCase):
    def test_portfolio_scope_loaded_from_settings(self):
        scope = config_module.get_settings().portfolio_scope

        self.assertEqual(scope["scope"], "declared_positions_only")
        self.assertFalse(scope["cash_included"])
        self.assertFalse(scope["total_portfolio_value_known"])
        self.assertEqual(scope["base_currency"], "GBP")
        self.assertEqual(scope["accounts_included"], ["GIA"])

    def test_declared_positions_only(self):
        self.assertIn("Portfolio scope: based on declared positions only", config_module.get_settings().personal_policy_context)
        self.assertIn("Sizing confidence: indicative only", config_module.get_settings().personal_policy_context)
        self.assertNotIn("exact GBP sizing allowed", config_module.get_settings().personal_policy_context)

    def test_declared_positions_only_summary_remains_indicative(self):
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
                "risk_limits": {},
                "behaviour_rules": {},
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

        self.assertIn("Portfolio scope: based on declared positions only", summary)
        self.assertIn("Sizing confidence: indicative only", summary)
        self.assertIn(
            "Concentration notes below are based on the declared positions snapshot only.",
            summary,
        )
        self.assertIn(
            "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known.",
            summary,
        )
        self.assertNotIn("exact GBP sizing allowed", summary)

    def test_personal_policy_context_mentions_declared_scope(self):
        self.assertIn("Portfolio Scope", config_module.get_settings().personal_policy_context)
        self.assertIn("Portfolio scope: based on declared positions only", config_module.get_settings().personal_policy_context)
        self.assertIn("Cash included: No", config_module.get_settings().personal_policy_context)
        self.assertIn("Total portfolio value known: No", config_module.get_settings().personal_policy_context)
        self.assertIn("Accounts included: GIA", config_module.get_settings().personal_policy_context)
        self.assertIn("Sizing confidence: indicative only", config_module.get_settings().personal_policy_context)
        self.assertIn(
            "Concentration notes below are based on the declared positions snapshot only.",
            config_module.get_settings().personal_policy_context,
        )
        self.assertNotIn("your full portfolio is 100% AI", config_module.get_settings().personal_policy_context)
        self.assertIn(
            "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known.",
            config_module.get_settings().personal_policy_context,
        )

    def test_full_portfolio_with_known_value_allows_exact_sizing(self):
        summary = build_portfolio_policy_summary(
            [],
            {
                "profile": {},
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "cash_included": True,
                    "total_portfolio_value_known": True,
                    "accounts_included": ["ISA", "GIA"],
                },
                "risk_limits": {},
                "behaviour_rules": {},
            },
        )

        self.assertIn("Portfolio scope: full portfolio", summary)
        self.assertIn("Cash included: Yes", summary)
        self.assertIn("Total portfolio value known: Yes", summary)
        self.assertIn("Sizing confidence: exact GBP sizing allowed", summary)
        self.assertNotIn("indicative only", summary)

    def test_full_portfolio_with_cash(self):
        summary = build_portfolio_policy_summary(
            [],
            {
                "profile": {},
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "cash_included": True,
                    "total_portfolio_value_known": True,
                    "accounts_included": ["ISA", "GIA"],
                },
                "risk_limits": {},
                "behaviour_rules": {},
            },
        )

        self.assertIn("Portfolio scope: full portfolio", summary)
        self.assertIn("Cash included: Yes", summary)
        self.assertIn("Total portfolio value known: Yes", summary)
        self.assertIn("Sizing confidence: exact GBP sizing allowed", summary)
        self.assertIn("Concentration notes below reflect the full portfolio.", summary)
        self.assertNotIn("indicative only", summary)

    def test_unknown_scope_prevents_hard_block(self):
        summary = build_portfolio_policy_summary(
            [],
            {
                "profile": {},
                "portfolio_scope": {
                    "scope": "unknown",
                    "cash_included": False,
                    "total_portfolio_value_known": False,
                    "accounts_included": [],
                },
                "risk_limits": {},
                "behaviour_rules": {},
            },
        )

        self.assertIn("Portfolio scope: unknown scope", summary)
        self.assertIn("Sizing confidence: indicative only", summary)
        self.assertIn(
            "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known.",
            summary,
        )
        self.assertNotIn("exact GBP sizing allowed", summary)

    def test_empty_portfolio_renders_clean_empty_state(self):
        summary = build_portfolio_policy_summary(
            [
                {},
                {"status": "none", "symbol": "NONE", "currency": "USD"},
                {"status": "flat", "symbol": "NONE", "currency": "USD"},
            ],
            {
                "profile": {},
                "portfolio_scope": {
                    "scope": "declared_positions_only",
                    "cash_included": False,
                    "total_portfolio_value_known": False,
                    "accounts_included": ["GIA"],
                },
                "risk_limits": {},
                "behaviour_rules": {},
            },
        )

        self.assertIn("No current positions configured.", summary)
        self.assertIn("Exposure calculations: not applicable.", summary)
        self.assertNotIn("Holdings count:", summary)
        self.assertNotIn("Currency mix:", summary)
        self.assertNotIn("NONE x1", summary)


if __name__ == "__main__":
    unittest.main()
