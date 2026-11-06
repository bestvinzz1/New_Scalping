import unittest
from unittest.mock import patch

from services.screening_service import ScreeningService


class ScreeningServiceTests(unittest.TestCase):
    def test_active_ticker_is_not_exited_when_value_drops(self):
        row = {
            "Ticker": "WIFI",
            "Value": "4500000000",
            "EXIT": "0",
        }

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

    def test_value_threshold_still_applies_to_new_tickers(self):
        row = {
            "Ticker": "WIFI",
            "Value": "4500000000",
            "EXIT": "0",
            "Range %": "6",
            "Stock Position %": "80",
            "Composite %": "10",
        }

        with patch.object(ScreeningService, "value_threshold", return_value=5_000_000_000):
            state_rows, _ = ScreeningService().process([row])

        self.assertEqual(state_rows, [])


if __name__ == "__main__":
    unittest.main()
