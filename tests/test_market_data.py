import unittest
from unittest.mock import patch

import pandas as pd

from committee.tools.market_data import DataFetcher, normalize_history_frame


class FakeTicker:
    def __init__(self, history_frame=None, info=None, history_error=None, info_error=None):
        self._history_frame = history_frame
        self._info = info or {}
        self._history_error = history_error
        self._info_error = info_error

    def history(self, period="2y"):
        if self._history_error:
            raise self._history_error
        return self._history_frame

    @property
    def info(self):
        if self._info_error:
            raise self._info_error
        return self._info


class MarketDataTests(unittest.TestCase):
    def test_normalize_history_frame_preserves_non_datetime_index(self):
        frame = pd.DataFrame({"Close": [1.0, 2.0]}, index=pd.Index([0, 1]))

        normalized = normalize_history_frame(frame)

        self.assertEqual(list(normalized.index), [0, 1])
        self.assertIsInstance(normalized, pd.DataFrame)

    def test_data_fetcher_handles_empty_history_and_missing_info(self):
        empty = pd.DataFrame()
        with patch("committee.tools.market_data.yf.Ticker", return_value=FakeTicker(empty, info_error=RuntimeError("boom"))):
            fetcher = DataFetcher("TSMC")

        self.assertTrue(fetcher.hist.empty)
        self.assertEqual(fetcher.info, {})

    def test_fetch_peers_handles_non_datetime_index(self):
        frame = pd.DataFrame({"Close": [1.0]}, index=pd.Index(["only-row"]))
        with patch("committee.tools.market_data.yf.Ticker", side_effect=[FakeTicker(pd.DataFrame(), {}), FakeTicker(frame, {"shortName": "Peer Co"})]):
            fetcher = DataFetcher("TSM")
            peers = fetcher.fetch_peers(["NVDA"])

        self.assertIn("NVDA", peers)
        self.assertEqual(list(peers["NVDA"]["hist"].index), ["only-row"])
        self.assertEqual(peers["NVDA"]["name"], "Peer Co")


if __name__ == "__main__":
    unittest.main()
