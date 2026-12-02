import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest
from services.position_metrics import DEFAULT_TABLE_COLUMNS


class MonitorPageTests(unittest.TestCase):
    def test_monitor_renders_fixed_original_table_without_atr_columns(self):
        sample = pd.DataFrame([{
            "Ticker": "UNVR",
            "Entry price": 1580.0,
            "Return since entry (%)": 0.63,
            "Today (%)": 2.25,
            "Avg Price": 1577.5,
            "BUY": "BUY",
            "BOW": "1,575 - 1,590",
            "Warning": "OK",
            "Support 2": 1500.0,
            "Support 1": 1550.0,
            "Distance to support (%)": 2.5,
            "Last price": 1590.0,
            "Distance to resistance (%)": 3.1,
            "Resistance 1": 1640.0,
            "Resistance 2": 1700.0,
            "Value (Bio)": 10.5,
            "Stock position (%)": 85.0,
            "Composite (%)": 30.0,
        }])
        with (
            patch("services.dashboard_data.load_current_positions", return_value=(sample, "2026-11-25T09:23:00+07:00")),
            patch("services.dashboard_data.load_current_buy_list", return_value=(pd.DataFrame(), None)),
        ):
            app = AppTest.from_file("../app_pages/monitor.py", default_timeout=20).run()
        if app.exception:
            self.fail(str(app.exception))

        self.assertFalse(app.multiselect)
        tables = [element.value for element in app.dataframe if "Ticker" in element.value.columns]
        self.assertEqual(len(tables), 1)
        self.assertEqual(list(tables[0].columns), DEFAULT_TABLE_COLUMNS)
        self.assertNotIn("ATR (14)", tables[0].columns)

    def test_live_terminal_and_trade_stats_render_without_exception(self):
        sample = pd.DataFrame([{
            "Ticker": "BDMN",
            "Entry price": 4830.0,
            "Entry time": "2026-11-25T09:15:00+07:00",
            "Return since entry (%)": 0.83,
            "Today (%)": 2.31,
            "Avg Price": 4830.0,
            "BUY": "BUY",
            "BOW": "4,830 - 4,860",
            "Warning": "OK",
            "Support 1": 4530.0,
            "Distance to support (%)": 7.0,
            "Last price": 4870.0,
            "Distance to resistance (%)": 3.1,
            "Resistance 1": 5025.0,
            "Value (Bio)": 7.72,
            "Stock position (%)": 78.57,
            "Composite (%)": 27.55,
        }])
        with (
            patch("services.dashboard_data.load_current_positions", return_value=(sample, "2026-11-25T09:23:00+07:00")),
            patch("services.dashboard_data.load_current_buy_list", return_value=(pd.DataFrame(), None)),
        ):
            app1 = AppTest.from_file("../app_pages/live_terminal.py", default_timeout=20).run()
            self.assertFalse(app1.exception, str(app1.exception))

        app2 = AppTest.from_file("../app_pages/trade_stats.py", default_timeout=20).run()
        self.assertFalse(app2.exception, str(app2.exception))


if __name__ == "__main__":
    unittest.main()
