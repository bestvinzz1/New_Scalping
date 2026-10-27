import unittest

from services.position_metrics import (
    DEFAULT_TABLE_COLUMNS,
    available_table_columns,
    calculate_position_metrics,
    safe_number,
)


class PositionMetricsTests(unittest.TestCase):
    def test_atr_distances_use_daily_atr_derived_from_exported_percentage(self):
        metrics = calculate_position_metrics(110, 100, 90, 120, 10)

        self.assertAlmostEqual(metrics["ATR (14)"], 11)
        self.assertAlmostEqual(metrics["Distance to Support 1 (ATR)"], 20 / 11)
        self.assertAlmostEqual(metrics["Distance to Resistance 1 (ATR)"], 10 / 11)
        self.assertAlmostEqual(metrics["S1-R1 Range (ATR)"], 30 / 11)
        self.assertAlmostEqual(metrics["Move Since Entry (ATR)"], 10 / 11)
        self.assertAlmostEqual(metrics["Entry to Support 1 (ATR)"], 10 / 11)
        self.assertAlmostEqual(metrics["Entry to Resistance 1 (ATR)"], 20 / 11)

    def test_distances_keep_negative_values_when_price_is_past_a_level(self):
        metrics = calculate_position_metrics(120, 100, 125, 110, 10)

        self.assertAlmostEqual(metrics["Distance to Support 1 (ATR)"], -5 / 12)
        self.assertAlmostEqual(metrics["Distance to Resistance 1 (ATR)"], -10 / 12)
        self.assertAlmostEqual(metrics["Distance to Resistance 1 (%)"], -10 / 120 * 100)

    def test_safe_number_returns_none_for_missing_or_invalid_values(self):
        for value in (None, "", float("nan"), float("inf"), "not-a-number"):
            with self.subTest(value=value):
                self.assertIsNone(safe_number(value))

    def test_missing_levels_and_zero_atr_do_not_become_zero_distances(self):
        missing = calculate_position_metrics(100, 90, None, None, 5)
        self.assertAlmostEqual(missing["ATR (14)"], 5)
        self.assertIsNone(missing["Distance to Support 1 (ATR)"])
        self.assertIsNone(missing["Distance to Resistance 1 (ATR)"])
        self.assertIsNone(missing["S1-R1 Range (ATR)"])
        self.assertIsNone(missing["Entry to Support 1 (ATR)"])

        zero_atr = calculate_position_metrics(100, 90, 80, 120, 0)
        self.assertIsNone(zero_atr["ATR (14)"])
        self.assertIsNone(zero_atr["Distance to Support 1 (ATR)"])
        self.assertIsNone(zero_atr["Distance to Resistance 1 (ATR)"])

    def test_missing_price_or_entry_does_not_create_move_metric(self):
        metrics = calculate_position_metrics(None, None, 90, 110, 5)
        self.assertIsNone(metrics["ATR (14)"])
        self.assertIsNone(metrics["Move Since Entry (ATR)"])
        self.assertIsNone(metrics["Distance to Support 1 (%)"])

    def test_default_and_optional_columns_ignore_unavailable_fields(self):
        available = set(DEFAULT_TABLE_COLUMNS + [
            "ATR (14)", "Distance to Resistance 1 (ATR)",
        ])
        selected_defaults = available_table_columns(DEFAULT_TABLE_COLUMNS, available)
        self.assertEqual(selected_defaults, DEFAULT_TABLE_COLUMNS)

        custom = available_table_columns(
            ["Ticker", "ATR (14)", "Missing field"], available
        )
        self.assertEqual(custom, ["Ticker", "ATR (14)"])


if __name__ == "__main__":
    unittest.main()
