from pathlib import Path
from unittest.mock import patch
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest


class TradingSizingPageTests(unittest.TestCase):
    def test_candidate_table_renders_tags_filters_and_simulation_action(self):
        page = Path(__file__).resolve().parents[1] / "app_pages" / "trading_sizing.py"
        positions = pd.DataFrame([{
            "Ticker": "TOBA",
            "Last Price": 100,
            "S1": 98,
            "R1": 130,
            "Value": 3_000_000_000,
            "DEBUG Daily High": 108,
            "DEBUG Daily Low": 100,
        }])
        snapshot = {
            "universe_codes": {"TOBA": "AB"},
            "daily_metrics": {
                "TOBA": {
                    "daily_value": 3_000_000_000,
                    "range_pct": 8,
                    "atr14_pct": 4,
                    "ma8_daily": 99,
                    "close": 100,
                }
            },
            "source_date": "2026-11-04",
        }

        with (
            patch("services.dashboard_data.load_latest_scan", return_value=None),
            patch("services.dashboard_data.load_latest_scan_universe", return_value=positions),
            patch("services.dashboard_data.load_latest_scan_prices", return_value={}),
            patch("services.universe_filter.load_universe_snapshot", return_value=snapshot),
            patch("services.paper_trading.load_paper_trades", return_value=[]),
            patch("services.paper_trading.auto_update_open_trades", return_value=0),
            patch("services.paper_trading.create_paper_trade") as create_trade,
        ):
            app = AppTest.from_file(str(page), default_timeout=30).run()
            if app.exception:
                self.fail(str(app.exception[0].value))

            self.assertTrue(app.dataframe)
            table = app.dataframe[0].value
            self.assertEqual(table.loc[0, "Saham"], "TOBA [AB]")
            self.assertEqual(table.loc[0, "Universe"], "AB")
            self.assertEqual(table.loc[0, "Stop Loss Price"], 98)
            self.assertEqual(table.loc[0, "Rekomendasi Lot"], 1500)

            buy_button = next(
                button for button in app.button if button.label == "Simulasi Buy"
            )
            buy_button.click().run()
            self.assertFalse(app.exception, str(app.exception[0].value) if app.exception else "")
            create_trade.assert_called_once()
            trade_fields = create_trade.call_args.kwargs
            self.assertEqual(trade_fields["universe_code"], "AB")
            self.assertEqual(trade_fields["sl_price"], 98)
            self.assertEqual(trade_fields["tp_price"], 130)
            self.assertEqual(trade_fields["daily_value"], 3_000_000_000)


if __name__ == "__main__":
    unittest.main()
