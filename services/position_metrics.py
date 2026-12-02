"""Pure calculations and column presets for the live position monitor."""

import math


DEFAULT_TABLE_COLUMNS = [
    "Sinyal masuk",
    "Ticker",
    "Entry price",
    "Return since entry (%)",
    "Today (%)",
    "Avg Price",
    "BUY",
    "BOW",
    "Warning",
    "Support 2",
    "Support 1",
    "% To Support",
    "Last Price",
    "% To Resist",
    "Resistance 1",
    "Resistance 2",
    "Value (Bio)",
    "Stock position (%)",
    "Composite (%)",
]

TECHNICAL_TABLE_COLUMNS = [
    "Ticker",
    "Entry price",
    "Last price",
    "ATR (14)",
    "Volatility ATR (%)",
    "Support 1",
    "Distance to Support 1 (%)",
    "Distance to Support 1 (ATR)",
    "Resistance 1",
    "Distance to Resistance 1 (%)",
    "Distance to Resistance 1 (ATR)",
    "S1-R1 Range (ATR)",
    "Move Since Entry (ATR)",
    "Entry to Support 1 (ATR)",
    "Entry to Resistance 1 (ATR)",
]


def available_table_columns(columns, available_columns):
    """Keep default or selected columns that exist in the current table data."""
    available = set(available_columns)
    return [column for column in columns if column in available]


def safe_number(value):
    """Convert finite numeric inputs to float; represent missing/invalid values as None."""
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _ratio(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    result = numerator / denominator
    return result if math.isfinite(result) else None


def calculate_position_metrics(
    last_price,
    entry_price,
    support_1,
    resistance_1,
    volatility_atr_pct,
):
    """Calculate daily ATR(14)-normalized distances from AFL's exported ATR percent."""
    last = safe_number(last_price)
    entry = safe_number(entry_price)
    support = safe_number(support_1)
    resistance = safe_number(resistance_1)
    atr_pct = safe_number(volatility_atr_pct)

    atr_now = None
    if last is not None and last > 0 and atr_pct is not None and atr_pct > 0:
        candidate_atr = last * atr_pct / 100
        if math.isfinite(candidate_atr) and candidate_atr > 0:
            atr_now = candidate_atr

    to_support = last - support if last is not None and support is not None else None
    to_resistance = resistance - last if resistance is not None and last is not None else None
    entry_to_support = entry - support if entry is not None and support is not None else None
    entry_to_resistance = resistance - entry if resistance is not None and entry is not None else None
    level_range = resistance - support if resistance is not None and support is not None else None
    move_since_entry = last - entry if last is not None and entry is not None else None
    distance_to_support_pct = _ratio(to_support, last)
    distance_to_resistance_pct = _ratio(to_resistance, last)

    return {
        "ATR (14)": atr_now,
        "Distance to Support 1 (ATR)": _ratio(to_support, atr_now),
        "Distance to Resistance 1 (ATR)": _ratio(to_resistance, atr_now),
        "S1-R1 Range (ATR)": _ratio(level_range, atr_now),
        "Move Since Entry (ATR)": _ratio(move_since_entry, atr_now),
        "Entry to Support 1 (ATR)": _ratio(entry_to_support, atr_now),
        "Entry to Resistance 1 (ATR)": _ratio(entry_to_resistance, atr_now),
        "Distance to Support 1 (%)": distance_to_support_pct * 100 if distance_to_support_pct is not None else None,
        "Distance to Resistance 1 (%)": distance_to_resistance_pct * 100 if distance_to_resistance_pct is not None else None,
    }
