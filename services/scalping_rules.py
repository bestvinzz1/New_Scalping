"""Pure scalping rules: BEI tick rounding, ATR ratios, BUY/BOW, and SELL levels."""

import math


def safe_number(value):
    """Convert finite numeric inputs to float; return None when invalid."""
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def idx_tick_size(price):
    """Return official IDX (BEI) tick size for a given price."""
    value = safe_number(price)
    if value is None or value <= 0:
        return None
    if value < 200:
        return 1
    if value < 500:
        return 2
    if value < 2_000:
        return 5
    if value < 5_000:
        return 10
    return 25


def floor_idx_price(price):
    """Round price down to the nearest official BEI tick multiple."""
    value = safe_number(price)
    if value is None or value <= 0:
        return None
    tick = idx_tick_size(value)
    if not tick:
        return None
    floored = math.floor((value + 1e-9) / tick) * tick
    # Guard against landing on a boundary where tick size drops (e.g. 200 -> 199).
    if floored <= 0:
        return float(tick)
    return float(floored)


def step_up_idx_ticks(price, ticks=3):
    """Step up N official BEI ticks starting from floor_idx_price(price)."""
    current = floor_idx_price(price)
    if current is None or ticks < 0:
        return current
    for _ in range(int(ticks)):
        tick = idx_tick_size(current)
        if not tick:
            break
        current += tick
    return float(current)


def step_down_idx_ticks(price, ticks=1):
    """Step down N official BEI ticks starting from floor_idx_price(price)."""
    current = floor_idx_price(price)
    if current is None or ticks < 0:
        return current
    for _ in range(int(ticks)):
        # Use tick size just below current when crossing a boundary (e.g. 200 -> 199, 500 -> 498)
        probe = max(1.0, current - 0.5)
        tick = idx_tick_size(probe)
        if not tick or current - tick <= 0:
            break
        current -= tick
    return float(current)


def compute_avg_price(row):
    """Return Avg Price (OpenInt from Valbury plugin) when within [Low, High], else Median/(H+L)/2."""
    high = safe_number(row.get("DEBUG Daily High", row.get("High")))
    low = safe_number(row.get("DEBUG Daily Low", row.get("Low")))
    has_range = high is not None and low is not None and high >= low > 0

    for key in ("Avg Price", "AvgPrice", "OpenInt", "OI"):
        val = safe_number(row.get(key))
        if val is not None and val > 0:
            if not has_range or (low <= val <= high):
                return val

    median = safe_number(row.get("Median Price"))
    if median is not None and median > 0:
        return median
    if has_range:
        return (high + low) / 2.0
    return safe_number(row.get("Last Price", row.get("Close")))


def compute_stk_atr_ratio(row):
    """Return stock move from Low (Last Price - Low) expressed as a multiple of ATR(14)."""
    direct = safe_number(row.get("STK(ATR)", row.get("Stock ATR Ratio")))
    if direct is not None and direct >= 0:
        return direct

    last = safe_number(row.get("Last Price", row.get("Close")))
    low = safe_number(row.get("DEBUG Daily Low", row.get("Low")))
    atr = safe_number(row.get("ATR14", row.get("ATR (14)")))
    if atr is None or atr <= 0:
        atr_pct = safe_number(row.get("Volatility ATR %", row.get("ATR14 %")))
        if last is not None and last > 0 and atr_pct is not None and atr_pct > 0:
            atr = last * atr_pct / 100.0

    if last is not None and low is not None and atr is not None and atr > 0 and last >= low:
        return (last - low) / atr
    return None


def compute_cmp_atr_ratio(row):
    """Return Composite/IHSG intraday move from Low ((Last - Low) / Composite ATR14)."""
    direct = safe_number(row.get("CMP(ATR)", row.get("Composite ATR Ratio", row.get("K_ihsg"))))
    if direct is not None and direct >= 0:
        return direct

    comp_close = safe_number(row.get("Composite Close", row.get("IHSG Close", row.get("Composite High", row.get("IHSG High")))))
    comp_low = safe_number(row.get("Composite Low", row.get("IHSG Low")))
    comp_atr = safe_number(row.get("Composite ATR14", row.get("IHSG ATR14")))
    if (
        comp_close is not None
        and comp_low is not None
        and comp_atr is not None
        and comp_atr > 0
        and comp_close >= comp_low
    ):
        return (comp_close - comp_low) / comp_atr
    return None


def compute_bow_buy_levels(last_price, avg_price):
    """
    Calculate BOW / BUY zone:
    - Lower bound: floor(Avg Price) to BEI tick
    - Upper bound: min(floor(Avg Price) + 3 ticks, floor(Avg Price * 1.02))
    """
    last = safe_number(last_price)
    avg = safe_number(avg_price)
    if avg is None or avg <= 0:
        return {
            "buy_lower": None,
            "buy_upper": None,
            "bow_range": "-",
            "buy_status": "-",
            "is_buy": False,
            "is_bow": False,
        }

    buy_lower = floor_idx_price(avg)
    three_ticks = step_up_idx_ticks(buy_lower, 3)
    two_pct_cap = floor_idx_price(avg * 1.02)
    buy_upper = max(buy_lower, min(three_ticks, two_pct_cap))
    # Realistis: menyentuh maksimal 1 tick di bawah batas atas (mis. 100-102 -> valid di 100/101, tidak pas 102)
    trigger_upper = max(buy_lower, step_down_idx_ticks(buy_upper, 1))
    bow_range = f"{buy_lower:,.0f} - {buy_upper:,.0f}"

    is_buy = last is not None and buy_lower <= last <= trigger_upper
    is_bow = last is not None and last > trigger_upper
    if is_buy:
        buy_status = "BUY"
    elif is_bow:
        buy_status = "BOW"
    elif last is not None and last < buy_lower:
        buy_status = "WAIT"
    else:
        buy_status = "-"

    return {
        "buy_lower": buy_lower,
        "buy_upper": buy_upper,
        "trigger_upper": trigger_upper,
        "bow_range": bow_range,
        "buy_status": buy_status,
        "is_buy": is_buy,
        "is_bow": is_bow,
    }


def compute_sell_levels(
    last_price,
    high_price,
    low_price,
    buy_price=None,
    avg_price=None,
    highest_since_buy=None,
):
    """
    Calculate Stoploss (-3% from buy_price), Breakeven Lock (+2.5%),
    and Trailing Sell (+3.5%, trail -1.5% from peak with min +1.5% lock,
    or High - 1/2 range if higher), all floored to BEI ticks.
    """
    last = safe_number(last_price)
    high = safe_number(high_price)
    low = safe_number(low_price)
    buy = safe_number(buy_price)
    avg = safe_number(avg_price)
    peak_buy = safe_number(highest_since_buy)

    sl_price = floor_idx_price(buy * 0.97) if buy is not None and buy > 0 else None
    has_range = high is not None and low is not None and high > low > 0
    daily_range = (high - low) if has_range else None

    if peak_buy is not None and buy is not None and buy > 0:
        if peak_buy >= buy * 1.035:
            trailing_active = True
            range_trail = floor_idx_price(high - daily_range / 2.0) if has_range else None
            profit_trail = floor_idx_price(peak_buy * 0.985)
            min_lock = floor_idx_price(buy * 1.015)
            trail_candidates = [x for x in (range_trail, profit_trail, min_lock) if x is not None]
            trailing_price = max(trail_candidates) if trail_candidates else None

            warn_range = floor_idx_price(high - daily_range / 3.0) if has_range else None
            warn_peak = floor_idx_price(peak_buy * 0.99)
            warn_min = floor_idx_price(buy * 1.02)
            warn_candidates = [x for x in (warn_range, warn_peak, warn_min) if x is not None]
            warning_price = max(warn_candidates) if warn_candidates else None
            if trailing_price is not None and (warning_price is None or warning_price <= trailing_price):
                warning_price = step_up_idx_ticks(trailing_price, 1)
        elif peak_buy >= buy * 1.025:
            trailing_active = True
            breakeven_floor = floor_idx_price(buy)
            trailing_price = breakeven_floor
            warn_be = floor_idx_price(buy * 1.01)
            warning_price = (
                max(warn_be, step_up_idx_ticks(breakeven_floor, 1))
                if (warn_be is not None and breakeven_floor is not None)
                else warn_be
            )
        else:
            trailing_active = False
            warning_price = None
            trailing_price = None
    else:
        trailing_active = (
            avg is None
            or avg <= 0
            or (high is not None and high >= avg * 1.05)
        )
        if trailing_active and has_range:
            warning_price = floor_idx_price(high - daily_range / 3.0)
            trailing_price = floor_idx_price(high - daily_range / 2.0)
            if buy is not None and buy > 0:
                breakeven_floor = floor_idx_price(buy)
                if breakeven_floor is not None:
                    warning_price = max(warning_price, breakeven_floor) if warning_price is not None else breakeven_floor
                    trailing_price = max(trailing_price, breakeven_floor) if trailing_price is not None else breakeven_floor
        else:
            warning_price = None
            trailing_price = None

    is_sl = sl_price is not None and last is not None and last <= sl_price
    is_trailing_sell = trailing_active and trailing_price is not None and last is not None and last <= trailing_price
    is_warning_sell = trailing_active and warning_price is not None and last is not None and last < warning_price

    if is_sl:
        warning_status = f"SL (<={sl_price:,.0f})"
    elif is_trailing_sell:
        warning_status = f"TRAILING SELL (<={trailing_price:,.0f})"
    elif is_warning_sell:
        warning_status = f"WARNING SELL (<{warning_price:,.0f})"
    else:
        warning_status = "OK"

    return {
        "sl_price": sl_price,
        "warning_price": warning_price,
        "trailing_price": trailing_price,
        "trailing_active": trailing_active,
        "is_sl": is_sl,
        "is_warning_sell": is_warning_sell,
        "is_trailing_sell": is_trailing_sell,
        "warning_status": warning_status,
    }


class IntradayGlitchGuard:
    """Reject stale/partial AmiBroker bar glitches where intraday High or cumulative Value regresses."""

    def __init__(self, value_drop_tolerance=0.95):
        self.value_drop_tolerance = value_drop_tolerance
        self._trade_date = None
        self._last_good = {}
        self._max_high = {}
        self._max_value = {}

    def reset(self):
        self._trade_date = None
        self._last_good.clear()
        self._max_high.clear()
        self._max_value.clear()

    def seed(self, rows):
        """Seed guard from persisted active rows so restart is protected immediately."""
        for row in rows or ():
            ticker = str(row.get("Ticker", "")).strip().upper()
            if not ticker:
                continue
            high = safe_number(row.get("DEBUG Daily High", row.get("High")))
            value = safe_number(row.get("Value"))
            self._last_good[ticker] = dict(row)
            if high is not None and high > 0:
                self._max_high[ticker] = max(self._max_high.get(ticker, 0.0), high)
            if value is not None and value > 0:
                self._max_value[ticker] = max(self._max_value.get(ticker, 0.0), value)

    def sanitize(self, rows, trade_date=None):
        """Return (sanitized_rows, glitched_info) substituting last good snapshot on regression."""
        if trade_date is not None and trade_date != self._trade_date:
            self.reset()
            self._trade_date = trade_date

        sanitized = []
        glitched = []
        for row in rows or ():
            ticker = str(row.get("Ticker", "")).strip().upper()
            if not ticker:
                sanitized.append(row)
                continue

            high = safe_number(row.get("DEBUG Daily High", row.get("High")))
            low = safe_number(row.get("DEBUG Daily Low", row.get("Low")))
            last = safe_number(row.get("Last Price", row.get("Close")))
            value = safe_number(row.get("Value"))

            prev_high = self._max_high.get(ticker)
            prev_value = self._max_value.get(ticker)
            reason = None

            if prev_high is not None and prev_high > 0 and high is not None and high > 0 and high < prev_high - 1e-6:
                reason = f"High turun {high:,.0f} < {prev_high:,.0f}"
            elif (
                prev_value is not None
                and prev_value > 0
                and value is not None
                and value >= 0
                and value < prev_value * self.value_drop_tolerance
            ):
                reason = f"Value turun {value / 1e9:.2f}B < {prev_value / 1e9:.2f}B"
            elif last is not None and high is not None and low is not None and low > 0 and (last <= 0 or high < low):
                reason = f"OHLC invalid (Last={last}, Low={low}, High={high})"

            if reason and ticker in self._last_good:
                sanitized.append(dict(self._last_good[ticker]))
                glitched.append((ticker, reason))
                continue

            self._last_good[ticker] = dict(row)
            if high is not None and high > 0:
                self._max_high[ticker] = max(prev_high or 0.0, high)
            if value is not None and value > 0:
                self._max_value[ticker] = max(prev_value or 0.0, value)
            sanitized.append(row)

        return sanitized, glitched
