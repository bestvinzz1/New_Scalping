import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta
import zlib

from core.v3_database import get_v3_connection, initialize_v3_database
from services.scalpingmonitor_v3 import (
    build_candidates,
    calculate_history_rankings,
    calculate_live_rankings,
    load_latest_rankings,
    load_open_positions,
    persist_live_rankings,
    refresh_eod_rankings,
    risk_reward_ratio,
    simulate_buy,
    update_paper_positions,
)
from services.v3_snapshot_observer import V3SnapshotObserver


class RelativeStrengthTests(unittest.TestCase):
    def test_risk_reward_ratio_uses_price_to_target_over_price_to_stop(self):
        self.assertEqual(risk_reward_ratio(1000, 900, 1300), 3)
        self.assertEqual(risk_reward_ratio(1000, 970, 1300), 10)
        self.assertIsNone(risk_reward_ratio(1000, 1000, 1300))
        self.assertIsNone(risk_reward_ratio(1000, 970, 1000))
        self.assertIsNone(risk_reward_ratio(None, 970, 1300))

    def test_weighted_rank_excludes_incomplete_data_and_tags_top50(self):
        rows = []
        for ticker, multiplier in (("AAA", 1.0), ("BBB", 1.5)):
            for day in range(127):
                trading_date = date(2026, 1, 1) + timedelta(days=day)
                rows.append({
                    "ticker": ticker,
                    "date": trading_date.isoformat(),
                    "close": 100 + day * multiplier,
                    "atr14_pct": 5.0,
                    "daily_value": 3_000_000_000,
                    "volume": 3_000_000,
                })
        rows = sorted(rows, key=lambda row: (row["ticker"], row["date"]))
        result = calculate_history_rankings(rows)
        latest = [row for row in result if row["evaluation_date"] == max(
            item["evaluation_date"] for item in result
        )]
        self.assertEqual(len(latest), 2)
        self.assertTrue(all(row["data_status"] == "COMPLETE" for row in latest))
        self.assertTrue(all(
            row["average_daily_value_20d"] == row["ma20"] * 3_000_000
            for row in latest
        ))
        ranks_by_ticker = {row["ticker"]: row["rs_rank"] for row in latest}
        self.assertEqual(ranks_by_ticker["AAA"], 2)
        self.assertEqual(ranks_by_ticker["BBB"], 1)
        self.assertTrue(all(row["universe_code"] for row in latest))

    def test_missing_atr_does_not_become_zero_or_ranked(self):
        rows = [
            {"ticker": "AAA", "date": f"2026-01-{day:02d}",
             "close": 100 + day, "atr14_pct": None}
            for day in range(1, 29)
        ]
        result = calculate_history_rankings(rows)
        latest = result[-1]
        self.assertEqual(latest["data_status"], "INCOMPLETE")
        self.assertIsNone(latest["weighted_rs_score"])
        self.assertIsNone(latest["rs_rank"])

    def test_eod_refresh_persists_ranks_universe_and_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "market.db"
            target = Path(temp_dir) / "v3.db"
            connection = sqlite3.connect(source)
            connection.executescript(
                """
                CREATE TABLE daily_technical (
                    ticker TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,
                    volume REAL,daily_value REAL,value REAL,range_pct REAL,atr14 REAL,
                    atr14_pct REAL,ma8_daily REAL,ma20 REAL,ma50 REAL,s1 REAL,r1 REAL,
                    low_52w REAL
                );
                CREATE TABLE stock_universe (ticker TEXT PRIMARY KEY,company_name TEXT);
                """
            )
            connection.executemany(
                "INSERT INTO stock_universe VALUES (?,?)",
                [("AAA", "Alpha"), ("BBB", "Beta"), ("COMPOSITE", "IHSG")],
            )
            for ticker, multiplier in (("AAA", 1.0), ("BBB", 1.5), ("COMPOSITE", 0.8)):
                for day in range(130):
                    trading_date = date(2026, 1, 1) + timedelta(days=day)
                    close = 100 + day * multiplier
                    connection.execute(
                        """INSERT INTO daily_technical VALUES
                           (?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?)""",
                        (
                            ticker, trading_date.isoformat(), close, close + 2, close - 2,
                            close, 1_000_000, 3_000_000_000, 3_000_000_000, 5,
                            5, 5, close - 1, close - 2, close - 3, close - 5,
                            close + 10, 1,
                        ),
                    )
            connection.commit()
            connection.close()

            result = refresh_eod_rankings(source, target)
            latest = load_latest_rankings(target)
            connection = get_v3_connection(target)
            try:
                index_rows = connection.execute(
                    "SELECT COUNT(*) FROM sm_index_history"
                ).fetchone()[0]
                universe_rows = connection.execute(
                    "SELECT COUNT(*) FROM sm_universe_history"
                ).fetchone()[0]
            finally:
                connection.close()

            self.assertEqual(result["complete"], 2)
            self.assertEqual(result["universe"], 2)
            self.assertEqual(len(latest), 2)
            self.assertTrue(all(row["data_status"] == "COMPLETE" for row in latest))
            self.assertTrue(all(row["universe_code"] == "ABCDE" for row in latest))
            self.assertGreater(index_rows, 0)
            self.assertGreater(universe_rows, 0)


class LiveRankingTests(unittest.TestCase):
    def test_live_ranking_uses_52_week_low_when_fractal_support_is_missing(self):
        periods = ("1d", "1w", "1m", "3m", "6m")
        row = {
            "Ticker": "FALL",
            "Last Price": 1000,
            "S1": 0,
            "R1": 1300,
            "52 Week Low": 980,
            "Support1 52W Low": 0,
            "Support1 Source": "FRACTAL",
            "Daily Value": 3_000_000_000,
            "Range %": 6,
            "ATR14 %": 5,
            "IHSG Weighted RS Score": 1,
        }
        for period in periods:
            row[f"ROC{period}"] = 5
            row[f"RS{period}"] = 5
            row[f"IHSG ROC{period}"] = 1
            row[f"IHSG RS{period}"] = 1
        row["Weighted RS Score"] = 5

        rankings = calculate_live_rankings([row], "2026-11-05")
        ranking = rankings[0]
        self.assertEqual(ranking["support1"], 980)
        self.assertEqual(ranking["support_source"], "52W_LOW")
        self.assertEqual(ranking["support_is_52w_low"], 1)

        candidates = build_candidates(
            [row],
            rankings,
            {
                "capital": 100_000_000,
                "risk_pct": 0.3,
                "allocation_pct": 25,
                "buy_fee_pct": 0.15,
                "sell_fee_pct": 0.25,
                "liquidity_min": 2_500_000_000,
                "volatility_min": 5,
                "max_positions": 8,
                "open_positions": [],
            },
        )
        self.assertEqual(candidates[0]["support1"], 980)
        self.assertTrue(candidates[0]["support_is_52w_low"])
        self.assertEqual(candidates[0]["risk_reward_ratio"], 15)
        self.assertTrue(candidates[0]["eligible"])

    def test_live_snapshot_builds_rankings_candidates_and_index_without_eod_import(self):
            rows = []
            for ticker, offset in (("AAA", 1.0), ("BBB", 0.0)):
                row = {
                    "Ticker": ticker,
                    "Last Price": 1000,
                    "S1": 980,
                    "R1": 1300,
                    "Daily Value": 3_000_000_000,
                    "Average Daily Value 20D": 12_000_000_000,
                    "Range %": 6,
                    "ATR14 %": 5,
                    "MA8 Daily": 990,
                    "MA13 Daily": 980,
                    "MA20 Daily": 970,
                    "MA55 Daily": 960,
                    "Support1 52W Low": 0,
                    "Support1 Source": "FRACTAL",
                    "IHSG Close": 7000,
                    "IHSG ATR14 %": 4,
                    "IHSG Weighted RS Score": 2,
                }
                values = {}
                for index, (period, _, _, _) in enumerate(
                    (("1d", 1, "A", 5), ("1w", 5, "B", 4), ("1m", 21, "C", 3),
                     ("3m", 63, "D", 2), ("6m", 126, "E", 1)),
                    start=1,
                ):
                    row[f"ROC{period}"] = offset * index
                    row[f"RS{period}"] = offset * index
                    row[f"IHSG ROC{period}"] = index / 2
                    row[f"IHSG RS{period}"] = index / 2
                    values[period] = row[f"RS{period}"]
                row["Weighted RS Score"] = sum(
                    values[period] * weight
                    for period, _, _, weight in (
                        ("1d", 1, "A", 5), ("1w", 5, "B", 4), ("1m", 21, "C", 3),
                        ("3m", 63, "D", 2), ("6m", 126, "E", 1),
                    )
                ) / 15
                rows.append(row)

            rankings = calculate_live_rankings(rows, "2026-11-05")
            aaa = next(row for row in rankings if row["ticker"] == "AAA")
            self.assertEqual(aaa["data_status"], "COMPLETE")
            self.assertEqual(aaa["rs_rank"], 1)
            self.assertEqual(aaa["universe_code"], "ABCDE")

            with tempfile.TemporaryDirectory() as temp_dir:
                database = Path(temp_dir) / "v3.db"
                result = persist_live_rankings(
                    {"scan_time": "2026-11-05T10:00:00+07:00", "rows": rows},
                    database,
                )
                persisted = load_latest_rankings(database)
                candidates = build_candidates(
                    rows,
                    persisted,
                    {
                        "capital": 100_000_000,
                        "risk_pct": 0.3,
                        "allocation_pct": 25,
                        "buy_fee_pct": 0.15,
                        "sell_fee_pct": 0.25,
                        "liquidity_min": 2_500_000_000,
                        "volatility_min": 5,
                        "max_positions": 8,
                        "open_positions": [],
                    },
                )
                connection = get_v3_connection(database)
                try:
                    benchmark = connection.execute(
                        "SELECT data_status FROM sm_index_history"
                    ).fetchone()
                finally:
                    connection.close()

                self.assertEqual(result["complete"], 2)
                self.assertEqual(len(persisted), 2)
                self.assertEqual(
                    next(row for row in persisted if row["ticker"] == "AAA")[
                        "average_daily_value_20d"
                    ],
                    12_000_000_000,
                )
                self.assertEqual(benchmark["data_status"], "COMPLETE")
                self.assertTrue(next(row for row in candidates if row["ticker"] == "AAA")["eligible"])


class PaperExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "v3.db"
        initialize_v3_database(self.database)
        self.candidate = {
            "ticker": "TEST",
            "universe_code": "ABCDE",
            "entry_price": 1000.0,
            "initial_sl": 980.0,
            "weighted_rs_score": 4.0,
            "ihsg_weighted_rs_score": 2.0,
            "rs_difference": 2.0,
            "eligible": True,
        }
        self.settings = {
            "capital": 100_000_000,
            "risk_pct": 0.3,
            "allocation_pct": 25,
            "max_positions": 8,
            "buy_fee_pct": 0.15,
            "sell_fee_pct": 0.25,
            "partial_tp_trigger_r": 3,
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_simulated_buy_is_isolated_and_risk_sized(self):
        position_id, lots = simulate_buy(
            self.candidate, self.settings, self.database
        )
        self.assertGreater(position_id, 0)
        self.assertGreater(lots, 0)
        positions = load_open_positions(self.database)
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["ticker"], "TEST")
        connection = get_v3_connection(self.database)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM sm_trade_transactions").fetchone()[0],
                1,
            )
        finally:
            connection.close()

    def test_partial_tp_then_break_even_exit_records_net_events(self):
        position_id, lots = simulate_buy(
            self.candidate, self.settings, self.database
        )
        shares = lots * 100
        target = 1000 + (1000 - 980) * 3
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": target}],
            scan_time="2026-11-05T10:00:00+07:00",
            database_file=self.database,
        )
        position = load_open_positions(self.database)[0]
        self.assertEqual(position["id"], position_id)
        self.assertEqual(position["current_sl"], 1000)
        self.assertTrue(position["partial_taken"])
        self.assertLess(position["remaining_shares"], shares)
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": 1000}],
            scan_time="2026-11-05T10:05:00+07:00",
            database_file=self.database,
        )
        connection = get_v3_connection(self.database)
        try:
            closed = connection.execute(
                "SELECT status,realized_pnl FROM sm_positions WHERE id=?",
                (position_id,),
            ).fetchone()
            events = [
                row[0] for row in connection.execute(
                    "SELECT event_type FROM sm_trade_transactions WHERE position_id=?",
                    (position_id,),
                )
            ]
        finally:
            connection.close()
        self.assertEqual(closed["status"], "CLOSED")
        self.assertIn("PARTIAL_TP", events)
        self.assertIn("BREAKEVEN_EXIT", events)

    def test_one_lot_position_keeps_its_shares_at_partial_target(self):
        candidate = {
            **self.candidate,
            "entry_price": 1_000_000.0,
            "initial_sl": 980_000.0,
        }
        settings = {**self.settings, "capital": 1_000_000_000}
        position_id, lots = simulate_buy(candidate, settings, self.database)
        self.assertEqual(lots, 1)
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": 1_060_000}],
            scan_time="2026-11-05T10:00:00+07:00",
            database_file=self.database,
        )
        position = load_open_positions(self.database)[0]
        self.assertEqual(position["id"], position_id)
        self.assertEqual(position["remaining_shares"], 100)
        self.assertEqual(position["current_sl"], 1_000_000)
        self.assertTrue(position["partial_taken"])
        connection = get_v3_connection(self.database)
        try:
            transactions = connection.execute(
                "SELECT COUNT(*) FROM sm_trade_transactions WHERE position_id=?",
                (position_id,),
            ).fetchone()[0]
            logs = connection.execute(
                "SELECT COUNT(*) FROM sm_trade_logs WHERE position_id=?",
                (position_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(transactions, 1)
        self.assertEqual(logs, 1)

    def test_daily_ma8_trailing_requires_confirmed_close(self):
        simulate_buy(self.candidate, self.settings, self.database)
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": 1060}],
            scan_time="2026-11-05T10:00:00+07:00",
            database_file=self.database,
        )
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": 1030, "MA8 Daily": 1040}],
            scan_time="2026-11-05T15:00:00+07:00",
            daily_close_confirmed=False,
            database_file=self.database,
        )
        self.assertEqual(len(load_open_positions(self.database)), 1)
        update_paper_positions(
            [{"Ticker": "TEST", "Last Price": 1030, "MA8 Daily": 1040}],
            scan_time="2026-11-05T16:20:00+07:00",
            daily_close_confirmed=True,
            database_file=self.database,
        )
        connection = get_v3_connection(self.database)
        try:
            status = connection.execute(
                "SELECT status,exit_reason FROM sm_positions"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(status["status"], "CLOSED_TRAILING")
        self.assertEqual(status["exit_reason"], "MA8_DAILY_TRAIL")

    def test_candidate_filters_do_not_use_moving_average(self):
        ranking = [{
            "ticker": "TEST", "universe_code": "A", "data_status": "COMPLETE",
            "rs_rank": 1, "weighted_rs_score": 3, "support1": 980,
            "resistance1": 1300, "low52w": 800, "daily_value": 3_000_000_000,
            "daily_range_pct": 6, "atr14_pct": 4,
        }]
        candidate = build_candidates(
            [{"Ticker":"TEST","Last Price":1000,"S1":980,"R1":1300,
              "Value":3_000_000_000,"Range %":6,"MA8 Daily":5000}],
            ranking,
            {"capital":100_000_000,"risk_pct":0.3,"allocation_pct":25,
             "buy_fee_pct":0.15,"sell_fee_pct":0.25,"open_positions":[]},
        )[0]
        self.assertTrue(candidate["eligible"])

    def test_observer_reads_legacy_snapshot_without_changing_source(self):
        source = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(source)
        connection.executescript(
            "CREATE TABLE scan_runs (id INTEGER,scan_time TEXT);"
            "CREATE TABLE scan_observations (scan_id INTEGER,ticker TEXT,is_today INTEGER,row_json BLOB);"
        )
        connection.execute(
            "INSERT INTO scan_runs VALUES (1,'2026-11-05T10:00:00+07:00')"
        )
        payload = zlib.compress(json.dumps({"Last Price": 1000}).encode("utf-8"))
        connection.execute(
            "INSERT INTO scan_observations VALUES (1,'TEST',1,?)", (payload,)
        )
        connection.commit()
        connection.close()

        observer = V3SnapshotObserver(self.database, source_database=source)
        self.assertTrue(observer.refresh_once())
        self.assertFalse(observer.refresh_once())
        connection = sqlite3.connect(source)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM scan_observations").fetchone()[0],
                1,
            )
        finally:
            connection.close()
        connection = get_v3_connection(self.database)
        try:
            snapshot = connection.execute(
                "SELECT ticker,last_price FROM sm_live_snapshot"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(tuple(snapshot), ("TEST", 1000))


if __name__ == "__main__":
    unittest.main()
