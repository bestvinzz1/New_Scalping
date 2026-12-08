import unittest
from unittest.mock import patch

from services.screening_service import ScreeningService


class ScreeningServiceTests(unittest.TestCase):
    def test_active_ticker_is_not_exited_when_value_drops(self):
        row = {
            "Ticker": "WIFI",
            "Value": "4500000000",
            "Avg Value 30D": "10000000000",
            "EXIT": "0",
        }

        with patch.object(ScreeningService, "current_hhmmss", return_value=93000):
            state_rows, close_high_rows = ScreeningService().process(
                [row],
                active_tickers={"WIFI"},
            )

        self.assertEqual(len(state_rows), 1)
        self.assertEqual(state_rows[0]["Ticker"], "WIFI")
        self.assertNotIn("_force_exit", state_rows[0])
        self.assertEqual(close_high_rows, [])

    def test_active_ticker_still_passes_through_on_afl_exit(self):
        row = {
            "Ticker": "WIFI",
            "Value": "4500000000",
            "EXIT": "1",
        }
        service = ScreeningService()

        state_rows, _ = service.process([row], active_tickers={"WIFI"})

        self.assertEqual(state_rows, [row])
        self.assertEqual(service.last_stats["exit_signals"], 1)

    def test_value_rules_sesi1_and_sesi2_or_logic(self):
        rows = [
            {
                "Ticker": "OVER_3B_LOW_13D",
                "Value": "3500000000",
                "Avg Value 13D": "20000000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "0.8",
                "CMP(ATR)": "0.20",
            },
            {
                "Ticker": "ABOVE_25B_AND_13D",
                "Value": "2800000000",
                "Avg Value 13D": "2500000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "0.8",
                "CMP(ATR)": "0.20",
            },
            {
                "Ticker": "OVER_65B_AND_13D",
                "Value": "6500000000",
                "Avg Value 13D": "5000000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "0.8",
                "CMP(ATR)": "0.20",
            },
            {
                "Ticker": "BELOW_25B_FLOOR",
                "Value": "2400000000",
                "Avg Value 13D": "1000000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "0.8",
                "CMP(ATR)": "0.20",
            },
        ]

        with patch.object(ScreeningService, "current_hhmmss", return_value=93000):
            s1_rows, _ = ScreeningService().process(rows)
        self.assertEqual([r["Ticker"] for r in s1_rows], ["OVER_3B_LOW_13D", "ABOVE_25B_AND_13D", "OVER_65B_AND_13D"])

        with patch.object(ScreeningService, "current_hhmmss", return_value=140000):
            s2_rows, _ = ScreeningService().process(rows, active_tickers={"OVER_3B_LOW_13D"})
        # Active ticker stays locked in ScreeningService until EXIT=1 (Sesi 2 cleanup runs once in main.py)
        by_t = {r["Ticker"]: r for r in s2_rows}
        self.assertIn("OVER_3B_LOW_13D", by_t)
        self.assertNotIn("_force_exit", by_t["OVER_3B_LOW_13D"])
        self.assertIn("OVER_65B_AND_13D", by_t)
        self.assertNotIn("ABOVE_25B_AND_13D", by_t)

    def test_value_2x_13d_average_detection(self):
        self.assertFalse(ScreeningService.is_value_2x_13d({"Value": "9999999999", "Avg Value 13D": "5000000000"}))
        self.assertTrue(ScreeningService.is_value_2x_13d({"Value": "10000000000", "Avg Value 13D": "5000000000"}))

    def test_minimum_daily_range_removed_and_atr_rules_applied(self):
        rows = [
            {
                "Ticker": "PASS_LOW_CMP",
                "Value": "6000000000",
                "Avg Value 13D": "4000000000",
                "Volatility ATR %": "4.0",
                "Today %": "3.0",
                "Range %": "1.5",
                "STK(ATR)": "0.375",
                "CMP(ATR)": "0.24",
            },
            {
                "Ticker": "FAIL_LOW_CMP_STK",
                "Value": "6000000000",
                "Avg Value 13D": "4000000000",
                "Volatility ATR %": "4.0",
                "STK(ATR)": "0.374",
                "CMP(ATR)": "0.24",
            },
            {
                "Ticker": "FAIL_LOW_ATR_PCT",
                "Value": "6000000000",
                "Avg Value 13D": "4000000000",
                "Volatility ATR %": "3.99",
                "STK(ATR)": "0.80",
                "CMP(ATR)": "0.20",
            },
            {
                "Ticker": "PASS_HIGH_CMP",
                "Value": "6000000000",
                "Avg Value 13D": "4000000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "1.20",
                "CMP(ATR)": "0.80",
            },
            {
                "Ticker": "FAIL_HIGH_CMP_STK",
                "Value": "6000000000",
                "Avg Value 13D": "4000000000",
                "Volatility ATR %": "5.0",
                "STK(ATR)": "1.19",
                "CMP(ATR)": "0.80",
            },
        ]

        with patch.object(ScreeningService, "current_hhmmss", return_value=93000):
            state_rows, _ = ScreeningService().process(rows)

        self.assertEqual(
            [row["Ticker"] for row in state_rows],
            ["PASS_LOW_CMP", "PASS_HIGH_CMP"],
        )

    def test_zero_cmp_atr_is_normalized_from_valid_market_rows(self):
        rows = [
            {
                "Ticker": "AADI",
                "Value": "6000000000",
                "Avg Value 30D": "4000000000",
                "Volatility ATR %": "5.0",
                "Stock Position %": "80",
                "Composite %": "60.0",
                "STK(ATR)": "2.0",
                "CMP(ATR)": "0.78",
            },
            {
                "Ticker": "IDEA",
                "Value": "6000000000",
                "Avg Value 30D": "4000000000",
                "Volatility ATR %": "5.0",
                "Stock Position %": "80",
                "Composite %": "0.0",
                "STK(ATR)": "0.60",
                "CMP(ATR)": "0.0",
            },
        ]

        with patch.object(ScreeningService, "current_hhmmss", return_value=93000):
            state_rows, _ = ScreeningService().process(rows)

        self.assertEqual([item["Ticker"] for item in state_rows], ["AADI"])


if __name__ == "__main__":
    unittest.main()
