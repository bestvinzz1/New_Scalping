import unittest
from unittest.mock import patch

from integrations.telegram.alert import TelegramAlert


class TelegramAlertTests(unittest.TestCase):
    def test_scalping_filter_displays_avg_price_and_atr_status(self):
        alert = TelegramAlert.__new__(TelegramAlert)
        alert.last_filter_tickers = None

        with patch.object(alert, "send_message") as send_message:
            alert.send_filter(
                [
                    {
                        "Ticker": "UNVR",
                        "Last Price": "1590",
                        "Avg Price": "1577.50",
                        "_bow_range": "1,575 - 1,590",
                        "_buy_status": "BUY",
                        "_market_value_rank": 18,
                        "Value": "10000000000",
                    },
                    {
                        "Ticker": "BRMS",
                        "Last Price": "320",
                        "Avg Price": "312.00",
                        "_bow_range": "312 - 318",
                        "_buy_status": "BOW",
                        "_market_value_rank": 4,
                        "Value": "50000000000",
                    },
                ],
                buy_list_rows={
                    "UNVR": {
                        "buy_price": 1590,
                        "highest_since_buy": 1610,
                        "lowest_since_buy": 1585,
                        "last_price": 1595,
                        "return_pct": 0.31,
                        "sl_price": 1540,
                    }
                },
            )

        message = send_message.call_args[0][0]
        self.assertIn("SAHAM", message)
        self.assertIn("ENTRY", message)
        self.assertIn("AVG", message)
        self.assertIn("BOW", message)
        self.assertIn("STATUS", message)
        self.assertIn("RANK", message)
        self.assertLess(message.index("BRMS"), message.index("UNVR"))
        self.assertIn("#4", message)
        self.assertIn("#18", message)
        self.assertIn("HIGH", message)
        self.assertIn("LOW", message)
        self.assertIn("1,610", message)
        self.assertIn("1,585", message)
        self.assertIn("BOUGHT", message)


if __name__ == "__main__":
    unittest.main()
