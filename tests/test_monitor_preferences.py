import tempfile
import unittest
from pathlib import Path

from services.monitor_preferences import (
    delete_column_preset,
    load_column_presets,
    save_column_preset,
)


class MonitorPreferencesTests(unittest.TestCase):
    def test_named_preset_persists_and_can_be_updated(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "preferences.db"

            save_column_preset("Technical", ["Ticker", "ATR (14)"], database)
            # A separate load call simulates closing and reopening a Streamlit session.
            self.assertEqual(
                load_column_presets(database),
                {"Technical": ["Ticker", "ATR (14)"]},
            )

            save_column_preset("Technical", ["Ticker", "Support 1"], database)
            self.assertEqual(
                load_column_presets(database),
                {"Technical": ["Ticker", "Support 1"]},
            )
            delete_column_preset("Technical", database)
            self.assertEqual(load_column_presets(database), {})


if __name__ == "__main__":
    unittest.main()
