import unittest

from streamlit.testing.v1 import AppTest
from services.position_metrics import TECHNICAL_TABLE_COLUMNS


class TechnicalPageTests(unittest.TestCase):
    def test_technical_page_renders_atr_and_support_resistance_metrics(self):
        app = AppTest.from_file("../app_pages/technical.py", default_timeout=20).run()
        if app.exception:
            self.fail(str(app.exception))

        tables = [element.value for element in app.dataframe if "Ticker" in element.value.columns]
        if not tables:
            self.skipTest("No active positions are present for the technical page UI test.")
        self.assertEqual(list(tables[0].columns), TECHNICAL_TABLE_COLUMNS)
        self.assertIn("ATR (14)", tables[0].columns)
        self.assertIn("Distance to Resistance 1 (ATR)", tables[0].columns)
        self.assertIn("Move Since Entry (ATR)", tables[0].columns)
        self.assertIn("S1-R1 Range (ATR)", tables[0].columns)


if __name__ == "__main__":
    unittest.main()
