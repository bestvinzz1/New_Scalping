import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from core.market_db import (
    get_market_connection,
    initialize_market_database,
    upsert_daily_technical,
    upsert_stock_universe,
)
from services.universe_filter import (
    calculate_top_gainer_codes,
    load_latest_daily_metrics,
    refresh_top_gainer_universe,
)


class UniverseFilterTests(unittest.TestCase):
    def test_top_fifty_periods_combine_codes_and_exclude_non_gainers(self):
        rows = []
        specifications = {
            "ABC": (50, 50, 50),
            "AB": (50, 50, 200),
            "C": (200, 200, 50),
        }
        for ticker in ("ABC", "AB", "C", "MID1", "MID2", "MID3", "LOW"):
            previous = specifications.get(ticker, (100, 100, 100))
            current = 101 if ticker == "LOW" else 110
            closes = [current] + [100] * 126
            closes[21] = previous[0]
            closes[63] = previous[1]
            closes[126] = previous[2]
            rows.extend(
                {"ticker": ticker, "close": close}
                for close in closes
            )

        rankings = calculate_top_gainer_codes(rows, top_n=5)

        self.assertEqual(rankings["ABC"]["universe_code"], "ABC")
        self.assertEqual(rankings["AB"]["universe_code"], "AB")
        self.assertEqual(rankings["C"]["universe_code"], "C")
        self.assertNotIn("LOW", rankings)

    def test_eod_rank_cache_persists_code_and_daily_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_file = Path(temp_dir) / "market_data.db"
            initialize_market_database(database_file)
            upsert_stock_universe(
                [{"ticker": "TEST", "is_active": 1}],
                database_file=database_file,
            )
            start = date(2026, 1, 1)
            rows = []
            for offset in range(127):
                trading_day = start + timedelta(days=offset)
                close = 110 if offset == 126 else 100
                rows.append({
                    "ticker": "TEST",
                    "date": trading_day.isoformat(),
                    "open": close,
                    "high": close * 1.10,
                    "low": close * 0.90,
                    "close": close,
                    "value": 3_000_000_000,
                })
            upsert_daily_technical(rows, database_file=database_file)

            first = refresh_top_gainer_universe(database_file)
            second = refresh_top_gainer_universe(database_file)
            metrics, source_date = load_latest_daily_metrics(database_file)

            self.assertEqual(first["TEST"], "ABC")
            self.assertEqual(second, first)
            self.assertEqual(source_date, rows[-1]["date"])
            self.assertEqual(metrics["TEST"]["daily_value"], 3_000_000_000)
            self.assertEqual(metrics["TEST"]["ma8_daily"], 101.25)
            self.assertGreater(metrics["TEST"]["range_pct"], 5)
            self.assertGreater(metrics["TEST"]["atr14_pct"], 5)

            connection = get_market_connection(database_file)
            try:
                cached_tag = connection.execute(
                    """SELECT universe_code FROM daily_technical
                       WHERE ticker='TEST' ORDER BY date DESC LIMIT 1"""
                ).fetchone()["universe_code"]
                cache_rows = connection.execute(
                    "SELECT COUNT(*) AS count FROM universe_rank_cache"
                ).fetchone()["count"]
            finally:
                connection.close()
            self.assertEqual(cached_tag, "ABC")
            self.assertEqual(cache_rows, 1)


if __name__ == "__main__":
    unittest.main()
