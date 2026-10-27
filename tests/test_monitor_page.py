import unittest

from streamlit.testing.v1 import AppTest
from services.position_metrics import DEFAULT_TABLE_COLUMNS


class MonitorPageTests(unittest.TestCase):
    def test_monitor_renders_fixed_original_table_without_atr_columns(self):
        app = AppTest.from_file("../app_pages/monitor.py", default_timeout=20).run()
        if app.exception:
            self.fail(str(app.exception))

        self.assertFalse(app.multiselect)
        tables = [element.value for element in app.dataframe if "Ticker" in element.value.columns]
        self.assertEqual(len(tables), 1)
        self.assertEqual(list(tables[0].columns), DEFAULT_TABLE_COLUMNS)
        self.assertNotIn("ATR (14)", tables[0].columns)


if __name__ == "__main__":
    unittest.main()
