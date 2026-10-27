"""Replay stored scanner observations with adjustable entry thresholds."""

import json
import zlib
from datetime import datetime


def _number(row, name, default=0.0):
    try:
        value = row.get(name, default)
        if value in (None, ""):
            return default
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _price(row):
    price = _number(row, "Last Price")
    return price if price > 0 else _number(row, "Close")


def _passes(row, scan_time, rules):
    if _number(row, "Range %") <= rules["range_min"]:
        return False

    composite = _number(row, "Composite %")
    stock_position = _number(row, "Stock Position %")
    close_high = _number(row, "ALERT Close=High") == 1
    if composite < rules["composite_low"]:
        structure_ok = stock_position > rules["position_low"]
    elif composite < rules["composite_high"]:
        structure_ok = stock_position > rules["position_high"]
    else:
        structure_ok = close_high
    if not structure_ok:
        return False

    value = _number(row, "Value")
    if value == 0:
        value = _number(row, "Value (Bio)") * 1_000_000_000
    current_time = scan_time.hour * 10000 + scan_time.minute * 100 + scan_time.second
    if 90000 <= current_time <= 120000:
        threshold = rules["value_morning"]
    elif 130000 <= current_time <= 161500:
        threshold = rules["value_afternoon"]
    else:
        return False
    return value > threshold


def replay_observations(observations, rules):
    """Return simulated closed episodes and positions still open at the end."""
    positions = {}
    trades = []
    active_date = None

    def close_position(ticker, position, exit_time, exit_price, reason):
        entry_price = position["entry_price"]
        if entry_price and exit_price:
            return_pct = (exit_price / entry_price - 1) * 100
        else:
            return_pct = None
        duration = (exit_time - position["entry_time"]).total_seconds() / 60
        trades.append({
            "ticker": ticker,
            "entry_time": position["entry_time"],
            "exit_time": exit_time,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "return_pct": return_pct,
            "duration_minutes": duration,
            "max_favorable_pct": position["max_favorable_pct"],
            "max_adverse_pct": position["max_adverse_pct"],
            "exit_reason": reason,
            "outcome": "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else "UNSCORED",
        })

    index = 0
    while index < len(observations):
        scan_time_text = observations[index][0]
        scan_time = datetime.fromisoformat(scan_time_text)
        trade_date = scan_time.date()
        batch = []
        while index < len(observations) and observations[index][0] == scan_time_text:
            batch.append(observations[index])
            index += 1

        if active_date is not None and trade_date != active_date:
            for ticker, position in list(positions.items()):
                close_position(ticker, position, position["last_time"], position["last_price"], "SESSION_END")
            positions.clear()
        active_date = trade_date

        scan_rows = {}
        for _, ticker, is_today, row_json in batch:
            try:
                if isinstance(row_json, bytes):
                    row_json = zlib.decompress(row_json).decode("utf-8")
                row = json.loads(row_json)
            except (TypeError, ValueError, zlib.error, UnicodeDecodeError):
                continue
            scan_rows[str(ticker).upper()] = (bool(is_today), row)

        # Existing positions get first chance to update/exit on this scan.
        for ticker, position in list(positions.items()):
            record = scan_rows.get(ticker)
            if not record:
                continue
            _, row = record
            price = _price(row)
            if price > 0:
                move = (price / position["entry_price"] - 1) * 100
                position["last_price"] = price
                position["last_time"] = scan_time
                position["max_favorable_pct"] = max(position["max_favorable_pct"], move)
                position["max_adverse_pct"] = min(position["max_adverse_pct"], move)
            if _number(row, "EXIT") == 1:
                close_position(ticker, position, scan_time, position["last_price"], "EXIT=1")
                del positions[ticker]

        # Enter only from bars that belong to this trading day.
        for ticker, (is_today, row) in scan_rows.items():
            if not is_today or ticker in positions or _number(row, "EXIT") == 1:
                continue
            if not _passes(row, scan_time, rules):
                continue
            entry_price = _price(row)
            if entry_price <= 0:
                continue
            positions[ticker] = {
                "entry_time": scan_time,
                "entry_price": entry_price,
                "last_time": scan_time,
                "last_price": entry_price,
                "max_favorable_pct": 0.0,
                "max_adverse_pct": 0.0,
            }

    open_positions = [
        {
            "ticker": ticker,
            "entry_time": position["entry_time"],
            "entry_price": position["entry_price"],
            "last_price": position["last_price"],
            "unrealized_return_pct": (position["last_price"] / position["entry_price"] - 1) * 100,
        }
        for ticker, position in positions.items()
    ]
    return trades, open_positions
