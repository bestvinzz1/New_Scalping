import json
import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path

from core.database import initialize_database
from services.dashboard_data import load_latest_scan_universe


class ScanUniverseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_file = Path(self.temp_dir.name) / "scanner.db"
        initialize_database(self.database_file)
        connection = sqlite3.connect(self.database_file)
        try:
            scan_id = connection.execute(
                "INSERT INTO scan_runs (scan_time) VALUES (?)",
                ("2026-11-04T10:00:00+07:00",),
            ).lastrowid
            for ticker, is_today in (("ACTIVE", 1), ("NOTACTIVE", 1), ("STALE", 0)):
                source_row = {
                    "Ticker": ticker,
                    "Last Price": "100.00",
                    "S1": "98.00",
                    "R1": "130.00",
                }
                connection.execute("""
                    INSERT INTO scan_observations (
                        scan_id, ticker, is_today, screen_status, row_json
                    ) VALUES (?, ?, ?, ?, ?)
                """, (
                    scan_id,
                    ticker,
                    is_today,
                    "ACTIVE" if ticker == "ACTIVE" else "CANDIDATE",
                    zlib.compress(json.dumps(source_row).encode("utf-8")),
                ))
            connection.commit()
        finally:
            connection.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_latest_universe_includes_fresh_unmonitored_stocks_but_not_stale_rows(self):
        universe = load_latest_scan_universe(self.database_file)

        self.assertEqual(set(universe["Ticker"]), {"ACTIVE", "NOTACTIVE"})
        self.assertIn("S1", universe.columns)
        self.assertIn("R1", universe.columns)


if __name__ == "__main__":
    unittest.main()
