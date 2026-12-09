"""Separate Buy List engine tracking BUY entries and SELL exits (SL / Warning / Trailing)."""

from datetime import datetime

from services.scalping_rules import (
    compute_avg_price,
    compute_bow_buy_levels,
    compute_sell_levels,
    safe_number,
)


MAX_BUY_TODAY_PCT = 10.0


class BuyListEngine:
    """Manage active BUY positions independently from the Scalping Filter List."""

    def __init__(self, active_buys=None, blocked_tickers=None):
        self.active_buys = dict(active_buys or {})
        self.blocked_tickers = {
            str(t).strip().upper()
            for t in (blocked_tickers or ())
            if str(t).strip()
        }

    def reset(self):
        self.active_buys.clear()
        self.blocked_tickers.clear()

    def update(
        self,
        filter_rows,
        today_rows_by_ticker=None,
        now_dt=None,
        haki_tickers=None,
        reentry_tickers=None,
        haki_counts=None,
    ):
        """
        Evaluate BUY entries from Scalping Filter List and SELL rules for active Buy positions.

        Returns a dict with:
        - current: list of active buy position dicts
        - new_buys: list of newly entered buy dicts
        - sells: list of closed buy dicts (SL, TRAILING_SELL, HAKI_SPIKE)
        - warnings: list of newly triggered WARNING SELL dicts
        - stoploss_tickers: set of tickers that hit -3% Stoploss (must also exit Scalping Filter)
        """
        now_dt = now_dt or datetime.now().astimezone()
        now_iso = now_dt.isoformat(timespec="seconds")
        today_rows_by_ticker = today_rows_by_ticker or {}
        haki_set = {
            str(t).strip().upper()
            for t in (haki_tickers or ())
            if str(t).strip()
        }
        reentry_set = {
            str(t).strip().upper()
            for t in (reentry_tickers or ())
            if str(t).strip()
        }
        haki_count_map = {
            str(t).strip().upper(): int(c)
            for t, c in (haki_counts or {}).items()
            if str(t).strip() and c
        }

        filter_by_ticker = {}
        for row in filter_rows:
            ticker = str(row.get("Ticker", "")).strip().upper()
            if ticker:
                filter_by_ticker[ticker] = row

        new_buys = []
        sells = []
        warnings = []
        stoploss_tickers = set()
        next_active = {}

        # 1. Evaluate existing active Buy positions.
        for ticker, prev in list(self.active_buys.items()):
            market_row = today_rows_by_ticker.get(ticker) or filter_by_ticker.get(ticker)
            if market_row is None:
                next_active[ticker] = prev.copy()
                continue

            last_price = safe_number(market_row.get("Last Price", market_row.get("Close")))
            high_price = safe_number(market_row.get("DEBUG Daily High", market_row.get("High")))
            low_price = safe_number(market_row.get("DEBUG Daily Low", market_row.get("Low")))
            avg_price = compute_avg_price(market_row)
            buy_price = safe_number(prev.get("buy_price"))
            exit_flag = safe_number(market_row.get("EXIT", 0)) == 1
            force_exit = bool(market_row.get("_force_exit"))

            prev_high = safe_number(prev.get("highest_since_buy")) or buy_price
            prev_low = safe_number(prev.get("lowest_since_buy")) or buy_price
            if last_price is not None and last_price > 0:
                highest_since_buy = max(prev_high, last_price) if prev_high else last_price
                lowest_since_buy = min(prev_low, last_price) if prev_low else last_price
            else:
                highest_since_buy = prev_high
                lowest_since_buy = prev_low

            sell_info = compute_sell_levels(
                last_price, high_price, low_price,
                buy_price=buy_price, avg_price=avg_price,
                highest_since_buy=highest_since_buy,
            )

            sell_reason = None
            if sell_info["is_sl"]:
                sell_reason = "STOPLOSS_3PCT"
                stoploss_tickers.add(ticker)
            elif sell_info["is_trailing_sell"]:
                sell_reason = "TRAILING_SELL"
            elif ticker in haki_set:
                sell_reason = "HAKI_SPIKE"
            elif force_exit:
                sell_reason = market_row.get("_exit_reason") or "SESI2_VALUE_FILTER"

            if sell_reason:
                self.blocked_tickers.add(ticker)
                return_pct = ((last_price / buy_price) - 1) * 100 if last_price and buy_price else None
                try:
                    duration_seconds = (now_dt - datetime.fromisoformat(prev["buy_time"])).total_seconds()
                except (KeyError, TypeError, ValueError):
                    duration_seconds = None

                closed = dict(prev)
                closed.update({
                    "sell_time": now_iso,
                    "sell_price": last_price,
                    "sell_reason": sell_reason,
                    "return_pct": return_pct,
                    "duration_seconds": duration_seconds,
                    "highest_since_buy": highest_since_buy,
                    "lowest_since_buy": lowest_since_buy,
                    "sl_price": sell_info["sl_price"],
                    "warning_price": sell_info["warning_price"],
                    "trailing_price": sell_info["trailing_price"],
                    "warning_status": sell_info["warning_status"],
                })
                sells.append(closed)
                continue

            bow_info = compute_bow_buy_levels(last_price, avg_price)
            updated = dict(prev)
            updated.update({
                "last_price": last_price,
                "avg_price": avg_price,
                "buy_lower": bow_info["buy_lower"],
                "buy_upper": bow_info["buy_upper"],
                "bow_range": bow_info["bow_range"],
                "high_price": high_price,
                "low_price": low_price,
                "highest_since_buy": highest_since_buy,
                "lowest_since_buy": lowest_since_buy,
                "sl_price": sell_info["sl_price"],
                "warning_price": sell_info["warning_price"],
                "trailing_price": sell_info["trailing_price"],
                "warning_status": sell_info["warning_status"],
                "return_pct": ((last_price / buy_price) - 1) * 100 if last_price and buy_price else None,
            })

            if sell_info["is_warning_sell"] and not prev.get("warning_triggered"):
                updated["warning_triggered"] = True
                warnings.append(updated.copy())
            elif not sell_info["is_warning_sell"]:
                updated["warning_triggered"] = False

            next_active[ticker] = updated

        # 2. Check Scalping Filter List for new BUY entries.
        # Aturan 1: Hindari Buy List di 30 menit pertama (09:00:00 - 09:29:59).
        hhmmss = now_dt.hour * 10000 + now_dt.minute * 100 + now_dt.second
        allow_new_buys = not (90000 <= hhmmss < 93000)

        for ticker, row in filter_by_ticker.items():
            if not allow_new_buys:
                break
            if ticker in next_active or ticker in stoploss_tickers or ticker in self.blocked_tickers:
                continue
            # Aturan 2: Hindari Re-entry hari yang sama & saham yang kena HAKI > 2x.
            if ticker in reentry_set or str(row.get("_event", "")).strip().upper() == "RE-ENTRY":
                continue
            if haki_count_map.get(ticker, 0) > 2:
                continue
            if safe_number(row.get("EXIT", 0)) == 1:
                continue

            last_price = safe_number(row.get("Last Price", row.get("Close")))
            # Aturan 3: Wajib Break H-1 (Last Price > Prev High).
            prev_high = safe_number(row.get("Prev High"))
            if prev_high is not None and prev_high > 0 and (last_price is None or last_price <= prev_high):
                continue
            # Aturan 4: Batasi kenaikan hari ini <= 10% (mencegah buy di pucuk).
            today_pct = safe_number(row.get("Today %"))
            if today_pct is None and last_price is not None:
                prev_close = safe_number(row.get("Prev Close", row.get("Previous Close")))
                if prev_close is not None and prev_close > 0:
                    today_pct = ((last_price / prev_close) - 1.0) * 100.0
            if today_pct is not None and today_pct > MAX_BUY_TODAY_PCT:
                continue
            high_price = safe_number(row.get("DEBUG Daily High", row.get("High")))
            low_price = safe_number(row.get("DEBUG Daily Low", row.get("Low")))
            avg_price = compute_avg_price(row)

            bow_info = compute_bow_buy_levels(last_price, avg_price)
            if not bow_info["is_buy"]:
                continue

            sell_info = compute_sell_levels(
                last_price, high_price, low_price,
                buy_price=last_price, avg_price=avg_price,
                highest_since_buy=last_price,
            )
            if sell_info["is_sl"] or sell_info["is_trailing_sell"]:
                continue

            buy_entry = {
                "ticker": ticker,
                "buy_time": now_iso,
                "buy_price": last_price,
                "last_price": last_price,
                "avg_price": avg_price,
                "high_price": high_price,
                "low_price": low_price,
                "buy_lower": bow_info["buy_lower"],
                "buy_upper": bow_info["buy_upper"],
                "bow_range": bow_info["bow_range"],
                "highest_since_buy": last_price,
                "lowest_since_buy": last_price,
                "sl_price": sell_info["sl_price"],
                "warning_price": sell_info["warning_price"],
                "trailing_price": sell_info["trailing_price"],
                "warning_status": sell_info["warning_status"],
                "warning_triggered": sell_info["is_warning_sell"],
                "return_pct": 0.0,
                "filter_entry_price": safe_number(row.get("_entry_price")),
                "filter_entry_time": row.get("_entry_time", ""),
                "entry_value_rank": safe_number(row.get("_market_value_rank")),
            }
            next_active[ticker] = buy_entry
            new_buys.append(buy_entry.copy())

        self.active_buys = next_active
        return {
            "current": list(next_active.values()),
            "new_buys": new_buys,
            "sells": sells,
            "warnings": warnings,
            "stoploss_tickers": stoploss_tickers,
        }
