from pathlib import Path
import tempfile
from datetime import datetime
from unittest.mock import patch
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest


class _FakeObserver:
    running = False

    def start(self, *_args):
        return False

    def stop(self, *_args):
        return None

    def refresh_once(self):
        return False


class ScalpingMonitorV3PageTests(unittest.TestCase):
    def test_watchlist_and_performance_tables_keep_numeric_sort_values(self):
        rankings = [
            self._ranking(
                "INDF", 54_836_305_920, rank=2,
                rs1d=1, rs1w=3, rs1m=1, rs3m=3, rs6m=1, rs_difference=1,
            ),
            self._ranking(
                "AUTO", 8_236_633_088, rank=23,
                rs1d=3, rs1w=1, rs1m=3, rs3m=1, rs6m=3, rs_difference=3,
            ),
            self._ranking(
                "AAA", 7_000_000_000, rank=1,
                rs1d=2, rs1w=2, rs1m=2, rs3m=2, rs6m=2, rs_difference=2,
            ),
        ]
        live_rows = [{
            "Ticker": "AUTO",
            "Last Price": 1_000,
            "S1": 980,
            "R1": 1_300,
            "Daily Value": 5_000_000_000,
            "Range %": 6,
            "ATR14 %": 5,
            "Support1 52W Low": 0,
            "Support1 Source": "FRACTAL",
        }]
        snapshot = {"scan_time": datetime.now().astimezone().isoformat()}
        history = [{
            "id": 1,
            "ticker": "AAA",
            "universe_code": "ABCDE",
            "status": "CLOSED_TP",
            "entry_time": "2026-11-05T10:00:00+07:00",
            "exit_time": "2026-11-05T11:00:00+07:00",
            "signal_time": "2026-11-05T09:59:00+07:00",
            "initial_lots": 1,
            "weighted_rs_score": 4.5,
            "entry_reason": "test",
            "partial_taken": False,
            "total_realized_pnl": 5_000,
            "allocation_value": 100_000,
        }]
        settings = {
            "capital": 100_000_000,
            "risk_pct": 0.3,
            "allocation_pct": 25,
            "max_positions": 8,
            "buy_fee_pct": 0.15,
            "sell_fee_pct": 0.25,
            "partial_tp_trigger_r": 3,
            "liquidity_min": 2_500_000_000,
            "volatility_min": 5,
            "scan_interval_seconds": 2,
            "observer_enabled": 0,
        }
        page = (
            Path(__file__).resolve().parents[1]
            / "app_pages"
            / "scalpingmonitor_v3.py"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "v3.db"
            with (
                patch("core.v3_database.V3_DATABASE_FILE", database),
                patch("services.scalpingmonitor_v3.load_latest_rankings", return_value=rankings),
                patch("services.scalpingmonitor_v3.load_latest_live_rows", return_value=live_rows),
                patch("services.scalpingmonitor_v3.load_open_positions", return_value=[]),
                patch("services.scalpingmonitor_v3.load_trade_history", return_value=history),
                patch("services.scalpingmonitor_v3.load_active_signals", return_value=[]),
                patch("services.scalpingmonitor_v3.read_latest_live_snapshot", return_value=snapshot),
                patch("services.v3_snapshot_observer.load_settings", return_value=settings),
                patch("services.v3_snapshot_observer.V3SnapshotObserver", _FakeObserver),
            ):
                st = __import__("streamlit")
                st.cache_data.clear()
                app = AppTest.from_file(str(page), default_timeout=30).run()

        if app.exception:
            self.fail(str(app.exception[0].value))

        tables = [element.value for element in app.dataframe]
        watchlists = [
            frame for frame in tables
            if "Average Daily Value 20D" in frame.columns
        ]
        self.assertEqual(len(watchlists), 6)
        watchlist = watchlists[0]
        expected_orders = [
            ["AUTO", "AAA", "INDF"],
            ["INDF", "AAA", "AUTO"],
            ["AUTO", "AAA", "INDF"],
            ["INDF", "AAA", "AUTO"],
            ["AUTO", "AAA", "INDF"],
            ["AUTO", "AAA", "INDF"],
        ]
        self.assertEqual(
            [frame["Symbol"].tolist() for frame in watchlists],
            expected_orders,
        )
        self.assertTrue(
            pd.api.types.is_numeric_dtype(watchlist["Average Daily Value 20D"])
        )
        self.assertTrue(
            pd.api.types.is_numeric_dtype(watchlist["Risk : Reward ke R1"])
        )
        self.assertEqual(
            watchlist["Symbol"].tolist(),
            ["AUTO", "AAA", "INDF"],
        )
        self.assertEqual(
            watchlist["Average Daily Value 20D"].tolist(),
            [8_236_633_088, 7_000_000_000, 54_836_305_920],
        )
        self.assertNotIn("Daily Range%", watchlist.columns)
        self.assertNotIn("RS Status", watchlist.columns)

        candidate_table = next(
            frame for frame in tables if "Recommended Lot" in frame.columns
        )
        for column in (
            "Entry", "Risk : Reward ke R1", "Recommended Lot", "Position Value"
        ):
            self.assertTrue(pd.api.types.is_numeric_dtype(candidate_table[column]))

        history_table = next(frame for frame in tables if "P/L (Rp)" in frame.columns)
        self.assertTrue(pd.api.types.is_numeric_dtype(history_table["P/L (Rp)"]))
        daily_table = next(frame for frame in tables if "Net P/L" in frame.columns)
        self.assertTrue(pd.api.types.is_numeric_dtype(daily_table["Net P/L"]))

    @staticmethod
    def _ranking(
        ticker,
        average_value,
        *,
        rank,
        rs1d,
        rs1w,
        rs1m,
        rs3m,
        rs6m,
        rs_difference,
    ):
        return {
            "ticker": ticker,
            "rs_rank": rank,
            "universe_code": "ABCDE",
            "company_name": None,
            "ma8": 3_280,
            "ma13": 3_284.62,
            "ma20": 3_291.5,
            "ma55": 3_310.91,
            "close": 1_000,
            "average_daily_value_20d": average_value,
            "atr14_pct": 3.3,
            "rs1d": rs1d,
            "rs1w": rs1w,
            "rs1m": rs1m,
            "rs3m": rs3m,
            "rs6m": rs6m,
            "support1": 900,
            "resistance1": 1_300,
            "weighted_rs_score": 5,
            "ihsg_weighted_rs_score": 2,
            "rs_difference": rs_difference,
            "rs_status": "OUTPERFORM",
            "daily_value": 5_000_000_000,
            "daily_range_pct": 4,
            "volume": 100_000,
            "support_source": "FRACTAL",
            "data_status": "COMPLETE",
        }


if __name__ == "__main__":
    unittest.main()
