import csv
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core.market_db import get_market_connection, initialize_market_database
from services.technical_service import TechnicalDailyService


class TechnicalDailyServiceTests(unittest.TestCase):
    def test_history_analysis_uses_requested_bars_and_current_afl_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            apx_path = root / "TechnicalDaily.apx"
            afl_path = root / "TechnicalDaily.afl"
            afl_path.write_text(
                'Filter = Universe;\nAddColumn(MA(C, 8), "MA8 Daily");',
                encoding="utf-8",
            )
            apx_path.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
                <AmiBroker-Analysis>
                    <General>
                        <FormulaPath>old.afl</FormulaPath>
                        <FormulaContent>old formula</FormulaContent>
                        <RangeAmount>1</RangeAmount>
                    </General>
                    <AnalysisSettings><RangeLength>0</RangeLength></AnalysisSettings>
                </AmiBroker-Analysis>""",
                encoding="utf-8",
            )
            service = TechnicalDailyService(apx_path=apx_path)
            analysis_path = service._create_analysis_file(252)
            try:
                root_node = ET.parse(analysis_path).getroot()
                general = root_node.find("General")
                self.assertEqual(general.findtext("RangeAmount"), "252")
                self.assertEqual(general.findtext("FormulaPath"), str(afl_path))
                self.assertIn("MA8 Daily", general.findtext("FormulaContent"))
                self.assertEqual(root_node.findtext(".//RangeLength"), "252")
            finally:
                analysis_path.unlink(missing_ok=True)

    def test_ingest_imports_all_daily_rows_and_computed_indicators(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            database_file = root / "market_data.db"
            initialize_market_database(database_file)
            buffer_file = root / "technical_history.csv"
            rows = [
                {
                    "Date": "2026-11-02",
                    "Ticker": "TEST",
                    "Open": "100",
                    "High": "108",
                    "Low": "99",
                    "Close": "105",
                    "Volume": "1000",
                    "Value": "105000",
                    "MA8 Daily": "102.50",
                    "Range %": "9.09",
                    "ATR14": "5.5",
                    "ATR14 %": "5.24",
                },
                {
                    "Date": "2026-11-03",
                    "Ticker": "TEST",
                    "Open": "105",
                    "High": "112",
                    "Low": "104",
                    "Close": "110",
                    "Volume": "2000",
                    "Value": "220000",
                    "MA8 Daily": "103.75",
                    "Range %": "7.69",
                    "ATR14": "6",
                    "ATR14 %": "5.45",
                },
            ]
            with buffer_file.open("w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)

            service = TechnicalDailyService(
                buffer_path=buffer_file,
                database_file=database_file,
            )
            result = service.ingest_buffer(buffer_file)

            connection = get_market_connection(database_file)
            try:
                stored = connection.execute(
                    """SELECT date, close, daily_value, ma8_daily, range_pct,
                              atr14, atr14_pct
                       FROM daily_technical ORDER BY date"""
                ).fetchall()
            finally:
                connection.close()

            self.assertEqual(result["inserted_tech"], 2)
            self.assertEqual(result["dates"], ["2026-11-02", "2026-11-03"])
            self.assertEqual(len(stored), 2)
            self.assertEqual(stored[1]["daily_value"], 220000)
            self.assertEqual(stored[1]["ma8_daily"], 103.75)
            self.assertEqual(stored[1]["range_pct"], 7.69)
            self.assertEqual(stored[1]["atr14"], 6)
            self.assertEqual(stored[1]["atr14_pct"], 5.45)


if __name__ == "__main__":
    unittest.main()
