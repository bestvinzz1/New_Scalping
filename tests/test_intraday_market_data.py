import unittest

import pandas as pd

from services.intraday_market_data import latest_completed_ma8


class IntradayMarketDataTests(unittest.TestCase):
    def test_ma8_uses_latest_completed_candle_and_ignores_forming_candle(self):
        index = pd.date_range(
            "2026-11-04T09:00:00+07:00",
            periods=10,
            freq="5min",
        )
        frame = pd.DataFrame({"Close": range(100, 110)}, index=index)

        result = latest_completed_ma8(
            frame,
            now=pd.Timestamp("2026-11-04T09:47:00+07:00"),
        )

        self.assertEqual(result["close"], 108.0)
        self.assertEqual(result["ma8"], 104.5)

    def test_ma8_returns_none_when_data_is_stale_or_has_too_few_bars(self):
        index = pd.date_range(
            "2026-11-04T09:00:00+07:00",
            periods=7,
            freq="5min",
        )
        short_frame = pd.DataFrame({"Close": range(100, 107)}, index=index)
        stale = latest_completed_ma8(
            short_frame,
            now=pd.Timestamp("2026-11-04T11:00:00+07:00"),
        )
        insufficient = latest_completed_ma8(
            short_frame,
            now=pd.Timestamp("2026-11-04T09:36:00+07:00"),
        )

        self.assertIsNone(stale)
        self.assertIsNone(insufficient)


if __name__ == "__main__":
    unittest.main()
