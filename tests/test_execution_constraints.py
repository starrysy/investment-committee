import unittest

import config as config_module


class ExecutionConstraintTests(unittest.TestCase):
    def test_fractional_allowed(self):
        execution = {
            "fractional_shares_allowed": True,
            "min_order_value_gbp": 1,
        }

        self.assertTrue(config_module.execution_order_can_afford_one_share(1.5, 10, execution))
        self.assertTrue(config_module.execution_order_can_afford_one_share(1.01, 10, execution))

    def test_min_order_blocks_small_notional(self):
        execution = {
            "fractional_shares_allowed": True,
            "min_order_value_gbp": 10,
        }

        self.assertFalse(config_module.execution_order_can_afford_one_share(9.99, 5, execution))
        self.assertTrue(config_module.execution_order_can_afford_one_share(10, 5, execution))

    def test_allowed_and_disallowed_instrument_kinds_follow_config(self):
        execution = {
            "allow_stocks": True,
            "allow_etfs": True,
            "allow_options": False,
            "allow_cfd": False,
            "allow_leverage": False,
            "allow_shorting": False,
        }

        self.assertTrue(config_module.execution_instrument_is_allowed("stock", execution))
        self.assertTrue(config_module.execution_instrument_is_allowed("adr", execution))
        self.assertTrue(config_module.execution_instrument_is_allowed("etf", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("option", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("cfd", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("leverage", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("shorting", execution))

    def test_options_disallowed(self):
        execution = {
            "allow_options": False,
        }

        self.assertFalse(config_module.execution_instrument_is_allowed("option", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("call", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("put", execution))

    def test_cfd_disallowed(self):
        execution = {
            "allow_cfd": False,
        }

        self.assertFalse(config_module.execution_instrument_is_allowed("cfd", execution))
        self.assertFalse(config_module.execution_instrument_is_allowed("contract_for_difference", execution))

    def test_unknown_instrument_kind_is_rejected(self):
        self.assertFalse(config_module.execution_instrument_is_allowed("structured_product"))

    def test_whole_share_only_requires_affordable_one_share(self):
        execution = {
            "fractional_shares_allowed": False,
            "min_order_value_gbp": 1,
        }

        self.assertTrue(config_module.execution_order_can_afford_one_share(10, 9.5, execution))
        self.assertFalse(config_module.execution_order_can_afford_one_share(9.99, 10, execution))
        self.assertFalse(config_module.execution_order_can_afford_one_share(0.5, 0.4, execution))

    def test_whole_share_only_blocks_expensive_stock(self):
        execution = {
            "fractional_shares_allowed": False,
            "min_order_value_gbp": 1,
        }

        self.assertFalse(config_module.execution_order_can_afford_one_share(9.99, 10, execution))
        self.assertTrue(config_module.execution_order_can_afford_one_share(10, 9.5, execution))


if __name__ == "__main__":
    unittest.main()
