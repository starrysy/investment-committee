import unittest

from committee.portfolio_policy import evaluate_policy_gate


class PolicyGateTests(unittest.TestCase):
    def test_hard_block_allowed_instruments(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                }
            },
            execution={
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
            instrument_kind="options",
            order_value_gbp=100,
        )

        self.assertTrue(result.hard_block)
        self.assertEqual(result.max_action_allowed, "DO_NOT_BUY")
        self.assertIn("execution.options", result.fired_rules)
        self.assertTrue(any("disallowed by the broker execution rules" in warning for warning in result.warnings))

    def test_stock_buy_does_not_fire_disallowed_instrument_rules(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                }
            },
            execution={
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
            instrument_kind="stock",
            order_value_gbp=100,
            proposed_position_pct=1.0,
        )

        self.assertFalse(result.hard_block)
        self.assertNotIn("execution.options", result.fired_rules)
        self.assertNotIn("execution.cfd", result.fired_rules)
        self.assertNotIn("execution.leverage", result.fired_rules)
        self.assertNotIn("execution.shorting", result.fired_rules)

    def test_hard_block_max_position(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                },
                "risk_limits": {
                    "max_single_stock_pct": 5.0,
                    "max_initial_new_position_pct": 1.0,
                }
            },
            execution={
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
            proposed_position_pct=6.0,
        )

        self.assertTrue(result.hard_block)
        self.assertEqual(result.max_action_allowed, "DO_NOT_BUY")
        self.assertIn("risk_limits.max_initial_new_position_pct", result.fired_rules)
        self.assertIn("risk_limits.max_single_stock_pct", result.fired_rules)
        self.assertTrue(any("Proposed position 6.0% exceeds" in warning for warning in result.warnings))

    def test_soft_breach_is_warning_only(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "declared_positions_only",
                    "total_portfolio_value_known": False,
                }
            },
            execution={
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

        self.assertFalse(result.hard_block)
        self.assertFalse(result.downgraded)
        self.assertEqual(result.max_action_allowed, "BUY")
        self.assertIn("portfolio_scope.declared_positions_only", result.fired_rules)
        self.assertTrue(
            any(
                "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known."
                in warning
                for warning in result.warnings
            )
        )

    def test_watchlist_does_not_run_new_order_execution_gates(self):
        result = evaluate_policy_gate(
            "WATCHLIST",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                }
            },
            execution={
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
            instrument_kind="options",
            order_value_gbp=0,
            proposed_position_pct=6.0,
        )

        self.assertFalse(result.hard_block)
        self.assertEqual(result.max_action_allowed, "WATCHLIST")
        self.assertEqual(result.warnings, [])
        self.assertEqual(result.fired_rules, [])

    def test_declared_only_scope_keeps_exposure_breach_as_warning(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "declared_positions_only",
                    "total_portfolio_value_known": False,
                },
                "risk_limits": {
                    "max_initial_new_position_pct": 1.0,
                    "max_single_stock_pct": 5.0,
                },
            },
            execution={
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
            proposed_position_pct=6.0,
        )

        self.assertFalse(result.hard_block)
        self.assertEqual(result.max_action_allowed, "BUY")
        self.assertIn("risk_limits.max_initial_new_position_pct", result.fired_rules)
        self.assertIn("risk_limits.max_single_stock_pct", result.fired_rules)
        self.assertIn("portfolio_scope.declared_positions_only", result.fired_rules)
        self.assertTrue(
            any(
                "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known."
                in warning
                for warning in result.warnings
            )
        )

    def test_incomplete_portfolio_scope_does_not_hard_block_exposure_breach(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "unknown",
                    "total_portfolio_value_known": False,
                },
                "risk_limits": {
                    "max_initial_new_position_pct": 1.0,
                    "max_single_stock_pct": 5.0,
                },
            },
            execution={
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
            proposed_position_pct=6.0,
        )

        self.assertFalse(result.hard_block)
        self.assertEqual(result.max_action_allowed, "BUY")
        self.assertIn("risk_limits.max_initial_new_position_pct", result.fired_rules)
        self.assertIn("risk_limits.max_single_stock_pct", result.fired_rules)
        self.assertTrue(
            any(
                "Portfolio scope is based on declared positions only; use indicative sizing until the full portfolio value is known."
                in warning
                for warning in result.warnings
            )
        )

    def test_behavioral_warnings_only_trigger_with_context(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                },
                "behaviour_rules": {
                    "no_chase_after_20pct_1m_run": True,
                    "require_earnings_check_before_buying_cyclicals": True,
                    "prefer_staggered_entries": True,
                    "avoid_buying_if_thesis_depends_only_on_momentum": True,
                },
                "warning_context": {
                    "one_month_return_pct": 25.0,
                    "is_cyclical": True,
                    "prefer_staggered_entries_trigger": True,
                    "momentum_only": True,
                },
            },
            execution={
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

        self.assertFalse(result.hard_block)
        self.assertFalse(result.downgraded)
        self.assertEqual(result.max_action_allowed, "BUY")
        self.assertIn("behavioural.no_chase_after_20pct_1m_run", result.fired_rules)
        self.assertIn("behavioural.require_earnings_check_before_buying_cyclicals", result.fired_rules)
        self.assertIn("behavioural.prefer_staggered_entries", result.fired_rules)
        self.assertIn("behavioural.avoid_buying_if_thesis_depends_only_on_momentum", result.fired_rules)
        self.assertTrue(
            any("cooling-off warning: no chase after a 20% one-month run." in warning for warning in result.warnings)
        )
        self.assertTrue(
            any(
                "cooling-off warning: require an earnings check before buying cyclicals." in warning
                for warning in result.warnings
            )
        )
        self.assertTrue(
            any("cooling-off warning: prefer staggered entries." in warning for warning in result.warnings)
        )
        self.assertTrue(
            any("cooling-off warning: avoid momentum-only buys." in warning for warning in result.warnings)
        )

    def test_broad_index_skips_cyclical_earnings_check_warning(self):
        result = evaluate_policy_gate(
            "BUY",
            policy={
                "portfolio_scope": {
                    "scope": "full_portfolio",
                    "total_portfolio_value_known": True,
                },
                "behaviour_rules": {
                    "no_chase_after_20pct_1m_run": True,
                    "require_earnings_check_before_buying_cyclicals": True,
                    "prefer_staggered_entries": False,
                    "avoid_buying_if_thesis_depends_only_on_momentum": False,
                },
                "warning_context": {
                    "one_month_return_pct": 25.0,
                    "is_broad_index": True,
                },
            },
            execution={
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

        self.assertFalse(result.hard_block)
        self.assertIn("behavioural.no_chase_after_20pct_1m_run", result.fired_rules)
        self.assertNotIn("behavioural.require_earnings_check_before_buying_cyclicals", result.fired_rules)
        self.assertTrue(
            any("cooling-off warning: no chase after a 20% one-month run." in warning for warning in result.warnings)
        )
        self.assertFalse(
            any(
                "cooling-off warning: require an earnings check before buying cyclicals." in warning
                for warning in result.warnings
            )
        )


if __name__ == "__main__":
    unittest.main()
