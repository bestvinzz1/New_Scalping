import tempfile
import unittest
from pathlib import Path
import sqlite3

from core.database import initialize_database
from services.paper_trading import (
    auto_update_open_trades,
    calculate_net_pnl_shares,
    calculate_position_size,
    create_paper_trade,
    idx_tick_size,
    load_paper_trades,
    passes_sizing_filters,
    stop_loss_below_support,
)


class PaperTradingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_file = Path(self.temp_dir.name) / "paper.db"
        initialize_database(self.database_file)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_position_size_obeys_risk_and_allocation_caps(self):
        size = calculate_position_size(
            1_000, 990, 100_000_000, 0.3, 20, 100_000_000,
        )

        self.assertEqual(size["risk_amount"], 300_000)
        self.assertEqual(size["lots"], 200)
        self.assertLessEqual(size["estimated_capital"], 20_000_000)

    def test_position_size_caps_lots_by_available_cash_including_buy_fee(self):
        size = calculate_position_size(
            1_000, 990, 100_000_000, 0.3, 20, 8_000_000,
        )

        self.assertEqual(size["lots"], 79)
        self.assertLessEqual(size["cash_required"], 8_000_000)

    def test_position_size_never_exceeds_strategy_risk_or_allocation_caps(self):
        size = calculate_position_size(
            1_000, 999, 100_000_000, 10, 100, 100_000_000,
        )

        self.assertEqual(size["risk_amount"], 300_000)
        self.assertEqual(size["lots"], 200)
        self.assertLessEqual(size["estimated_capital"], 20_000_000)

    def test_missing_values_and_nonpositive_risk_return_no_lots(self):
        missing = calculate_position_size(
            float("nan"), 990, 100_000_000, 0.3, 20, 100_000_000,
        )
        invalid_stop = calculate_position_size(
            1_000, 1_000, 100_000_000, 0.3, 20, 100_000_000,
        )

        self.assertEqual(missing["lots"], 0)
        self.assertIsNotNone(missing["warning"])
        self.assertEqual(invalid_stop["lots"], 0)
        self.assertIsNotNone(invalid_stop["warning"])

    def test_idx_tick_size_uses_price_tiers(self):
        self.assertEqual(idx_tick_size(150), 1)
        self.assertEqual(idx_tick_size(300), 2)
        self.assertEqual(idx_tick_size(1_000), 5)
        self.assertEqual(idx_tick_size(3_000), 10)
        self.assertEqual(idx_tick_size(6_000), 25)

    def test_initial_stop_loss_is_one_idx_tick_below_support(self):
        self.assertEqual(stop_loss_below_support(150), 149)
        self.assertEqual(stop_loss_below_support(300), 298)
        self.assertEqual(stop_loss_below_support(1_000), 995)
        self.assertEqual(stop_loss_below_support(3_000), 2_990)
        self.assertEqual(stop_loss_below_support(6_000), 5_975)
        self.assertIsNone(stop_loss_below_support(None))

    def test_sizing_filters_enforce_universe_liquidity_volatility_and_levels(self):
        eligible = {
            "range_pct": 5.01,
            "atr14_pct": 2.0,
            "universe_code": "AB",
        }
        self.assertTrue(passes_sizing_filters(100, 97, 125, 2_500_000_000, **eligible))
        self.assertFalse(passes_sizing_filters(100, 97, 125, 2_499_999_999, **eligible))
        self.assertFalse(passes_sizing_filters(100, 96.9, 125, 3_000_000_000, **eligible))
        self.assertFalse(passes_sizing_filters(100, 97, 124.99, 3_000_000_000, **eligible))
        self.assertFalse(passes_sizing_filters(
            100, 97, 125, 3_000_000_000,
            range_pct=5, atr14_pct=5, universe_code="A",
        ))
        self.assertFalse(passes_sizing_filters(
            100, 97, 125, 3_000_000_000,
            range_pct=6, universe_code="",
        ))

    def test_resistance_target_closes_the_entire_position(self):
        trade_id = create_paper_trade(
            ticker="TEST",
            entry_price=100,
            sl_price=90,
            tp_price=130,
            lots=10,
            reason="test",
            universe_code="ABC",
            daily_value=3_000_000_000,
            ma8_daily=105,
            database_file=self.database_file,
        )

        closed = auto_update_open_trades(
            {"TEST": 130},
            now="2026-11-04T10:00:00+07:00",
            database_file=self.database_file,
        )
        trade = next(
            item for item in load_paper_trades(database_file=self.database_file)
            if item["id"] == trade_id
        )
        expected_pnl, _ = calculate_net_pnl_shares(100, 130, 1_000, 0.15, 0.25)

        self.assertEqual(closed, 1)
        self.assertEqual(trade["status"], "TP")
        self.assertEqual(trade["exit_reason"], "RESISTANCE_1")
        self.assertEqual(trade["universe_code"], "ABC")
        self.assertEqual(trade["daily_value"], 3_000_000_000)
        self.assertAlmostEqual(trade["pnl_rp"], expected_pnl)

    def test_daily_ma8_breakdown_exits_the_open_position(self):
        create_paper_trade(
            ticker="TEST",
            entry_price=100,
            sl_price=90,
            tp_price=130,
            lots=10,
            reason="test",
            database_file=self.database_file,
        )
        closed = auto_update_open_trades(
            {"TEST": 120},
            ma8_daily={"TEST": 121},
            now="2026-11-04T10:05:00+07:00",
            database_file=self.database_file,
        )
        trade = load_paper_trades(database_file=self.database_file)[0]
        self.assertEqual(closed, 1)
        self.assertEqual(trade["status"], "CLOSED")
        self.assertEqual(trade["exit_reason"], "MA8_DAILY_TRAIL")
        self.assertEqual(trade["ma8_daily"], 121)
        self.assertAlmostEqual(
            trade["pnl_rp"],
            calculate_net_pnl_shares(100, 120, 1_000, 0.15, 0.25)[0],
        )

    def test_daily_ma8_holds_when_price_is_at_or_above_average_or_missing(self):
        create_paper_trade(
            ticker="TEST",
            entry_price=100,
            sl_price=90,
            tp_price=130,
            lots=10,
            reason="test",
            database_file=self.database_file,
        )
        auto_update_open_trades({"TEST": 130}, database_file=self.database_file)

        self.assertEqual(
            auto_update_open_trades({"TEST": 120}, database_file=self.database_file),
            0,
        )
        self.assertEqual(
            auto_update_open_trades(
                {"TEST": 120},
                ma8_daily={"TEST": 120},
                database_file=self.database_file,
            ),
            0,
        )
        self.assertEqual(
            auto_update_open_trades(
                {"TEST": 120},
                ma8_daily={"TEST": 119},
                database_file=self.database_file,
            ),
            0,
        )

    def test_support_stop_closes_position_without_waiting_for_ma8(self):
        create_paper_trade(
            ticker="TEST",
            entry_price=100,
            sl_price=90,
            tp_price=130,
            lots=10,
            reason="test",
            database_file=self.database_file,
        )
        closed = auto_update_open_trades(
            {"TEST": 90},
            ma8_daily={"TEST": 80},
            now="2026-11-04T10:05:00+07:00",
            database_file=self.database_file,
        )
        trade = load_paper_trades(database_file=self.database_file)[0]

        self.assertEqual(closed, 1)
        self.assertEqual(trade["status"], "SL")
        self.assertEqual(trade["exit_reason"], "INITIAL_SL")

    def test_stop_auto_close_and_duplicate_open_ticker_are_handled(self):
        create_paper_trade(
            ticker="TEST",
            entry_price=100,
            sl_price=95,
            tp_price=125,
            lots=2,
            reason="test",
            database_file=self.database_file,
        )
        with self.assertRaises(ValueError):
            create_paper_trade(
                ticker="TEST",
                entry_price=100,
                sl_price=95,
                tp_price=125,
                lots=2,
                reason="duplicate",
                database_file=self.database_file,
            )

        self.assertEqual(
            auto_update_open_trades(
                {"TEST": 94},
                database_file=self.database_file,
            ),
            1,
        )
        self.assertEqual(
            load_paper_trades(database_file=self.database_file)[0]["status"],
            "SL",
        )

    def test_create_trade_migrates_existing_legacy_database_schema(self):
        legacy_database = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(legacy_database)
        try:
            connection.execute("""
                CREATE TABLE paper_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    signal_time TEXT,
                    entry_time TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    sl_price REAL NOT NULL,
                    tp_price REAL NOT NULL,
                    lots INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    exit_time TEXT,
                    exit_price REAL,
                    pnl_rp REAL,
                    pnl_pct REAL,
                    reason TEXT,
                    confidence REAL,
                    signal_reason TEXT,
                    entry_fee_pct REAL NOT NULL DEFAULT 0.15,
                    exit_fee_pct REAL NOT NULL DEFAULT 0.25,
                    risk_amount REAL
                )
            """)
            connection.commit()
        finally:
            connection.close()

        trade_id = create_paper_trade(
            ticker="MIGR",
            entry_price=100,
            sl_price=90,
            tp_price=130,
            lots=10,
            reason="legacy migration test",
            database_file=legacy_database,
        )
        trade = load_paper_trades(database_file=legacy_database)[0]

        self.assertEqual(trade["id"], trade_id)
        self.assertEqual(trade["initial_sl_price"], 90)
        self.assertEqual(trade["remaining_shares"], 1_000)


if __name__ == "__main__":
    unittest.main()
