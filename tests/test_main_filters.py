import unittest

from main import filter_max_today


class MaxTodayFilterTests(unittest.TestCase):
    def test_excludes_new_ticker_above_eight_percent(self):
        rows = [
            {"Ticker": "LOW", "Today %": "8.00"},
            {"Ticker": "HIGH", "Today %": "8.01"},
        ]

        filtered = filter_max_today(rows)

        self.assertEqual([row["Ticker"] for row in filtered], ["LOW"])

    def test_keeps_active_ticker_above_eight_percent(self):
        rows = [{"Ticker": "WIFI", "Today %": "12.5"}]

        filtered = filter_max_today(rows, active_tickers={"wifi"})

        self.assertEqual(filtered, rows)

    def test_keeps_high_index_close_high_row_for_alert(self):
        row = {
            "Ticker": "WIFI",
            "Today %": "12.5",
            "Composite %": "80",
            "ALERT Close=High": "1",
        }

        self.assertEqual(filter_max_today([row]), [row])


if __name__ == "__main__":
    unittest.main()
