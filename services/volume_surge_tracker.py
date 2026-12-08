"""5-minute 2-bar Volume Explosion tracker backed by 2-day MA(13) bar history."""

from collections import deque
from datetime import datetime, timedelta

from services.scalping_rules import safe_number


class VolumeSurgeTracker:
    """
    Detect real-time 5-minute MA(13) volume surges:
    (live MA13 >= 2x prev MA13 OR 2 consecutive green bars >= 1.75x prev MA13)
    with prev MA13 value >= 150M Rp, green bar (close > open), daily value > 1B,
    and (bar value >= 2B OR daily value > 3x Avg Value 13D),
    warm-started from up to 2 trading days of 5-minute bars.
    """

    def __init__(
        self,
        initial_bars=None,
        ma_period=13,
        min_ratio=2.0,
        min_bar_surge_ratio=1.75,
        min_bar_value_rp=2_000_000_000.0,
        bypass_avg13d_ratio=3.0,
        min_daily_value_rp=1_000_000_000.0,
        min_ma13_value_rp=150_000_000.0,
        cooldown_seconds=300,
    ):
        self.ma_period = int(ma_period)
        self.min_ratio = float(min_ratio)
        self.min_bar_surge_ratio = float(min_bar_surge_ratio)
        self.min_bar_value_rp = float(min_bar_value_rp)
        self.bypass_avg13d_ratio = float(bypass_avg13d_ratio)
        self.min_daily_value_rp = float(min_daily_value_rp)
        self.min_ma13_value_rp = float(min_ma13_value_rp)
        self.cooldown = timedelta(seconds=cooldown_seconds)
        self.closed_bars = {}
        self.live_state = {}
        self.last_alert_slot = {}
        self.last_alert_at = {}
        self.watchlist_surge_today = {}
        if initial_bars:
            self.load_initial_bars(initial_bars)

    def load_initial_bars(self, bars):
        """Seed closed 5m bars from persisted 2-day history (chronologically ordered)."""
        for bar in bars:
            ticker = str(bar.get("ticker", "")).strip().upper()
            if not ticker:
                continue
            hist = self.closed_bars.setdefault(ticker, deque(maxlen=max(26, self.ma_period * 2)))
            hist.append({
                "trade_date": str(bar.get("trade_date", "")),
                "bar_slot": str(bar.get("bar_slot", "")),
                "ticker": ticker,
                "bar_lot": float(bar.get("bar_lot") or 0.0),
                "bar_value": float(bar.get("bar_value") or 0.0),
                "open_price": safe_number(bar.get("open_price")),
                "close_price": safe_number(bar.get("close_price")),
                "cum_volume": safe_number(bar.get("cum_volume")),
                "cum_value": safe_number(bar.get("cum_value")),
            })

    def reset_day(self):
        """Clear daily alert locks at end-of-day while preserving 2-day closed bar MA history."""
        self.live_state.clear()
        self.last_alert_slot.clear()
        self.last_alert_at.clear()
        self.watchlist_surge_today.clear()

    @staticmethod
    def _slot_key(now_dt):
        return f"{now_dt.hour:02d}:{(now_dt.minute // 5) * 5:02d}"

    def _compute_prev_and_live_ma(self, history, current_lot):
        """
        Return (prev_ma13_lot, live_ma13_lot, prev_ma13_value) matching TradingView MA(13) on 5m bars:
        - prev_ma13_lot: average lot of last 13 closed bars
        - live_ma13_lot: average lot of last 12 closed bars + current live bar
        - prev_ma13_value: average Rp value of last 13 closed bars
        """
        if len(history) < self.ma_period:
            return None, None, None
        prev_window = history[-self.ma_period:]
        prev_ma = sum(b["bar_lot"] for b in prev_window) / self.ma_period
        prev_ma_val = sum(b["bar_value"] for b in prev_window) / self.ma_period
        live_window = history[-(self.ma_period - 1):] if self.ma_period > 1 else []
        live_ma = (sum(b["bar_lot"] for b in live_window) + current_lot) / self.ma_period
        return prev_ma, live_ma, prev_ma_val

    def update(self, rows, now_dt=None):
        """
        Update 5-minute bars from scan snapshot and return:
        - events: list of newly triggered 2-bar Volume Surge alerts
        - dirty_bars: list of bar dicts updated on this scan for DB upsert
        - metrics: per-ticker current 5m lot/ratio metrics
        """
        now_dt = now_dt or datetime.now().astimezone()
        hhmmss = now_dt.hour * 10000 + now_dt.minute * 100 + now_dt.second
        in_sesi1 = 90000 <= hhmmss < 120000
        in_sesi2 = 133000 <= hhmmss <= 160000
        if not (in_sesi1 or in_sesi2):
            return {"events": [], "dirty_bars": [], "metrics": {}}

        trade_date = now_dt.strftime("%Y-%m-%d")
        bar_slot = self._slot_key(now_dt)
        now_iso = now_dt.isoformat(timespec="seconds")

        dirty_bars = []
        events = []
        metrics = {}

        for row in rows or ():
            ticker = str(row.get("Ticker", "")).strip().upper()
            if not ticker:
                continue

            cum_vol = safe_number(row.get("Daily Volume", row.get("Volume")))
            cum_val = safe_number(row.get("Value"))
            if cum_val is None:
                val_bio = safe_number(row.get("Value (Bio)"))
                cum_val = val_bio * 1_000_000_000.0 if val_bio is not None else None
            price = safe_number(row.get("Last Price", row.get("Close")))
            daily_open = safe_number(row.get("Daily Open", row.get("Open")))

            if cum_vol is None or cum_val is None or price is None or price <= 0:
                continue

            hist = self.closed_bars.setdefault(ticker, deque(maxlen=max(26, self.ma_period * 2)))
            st = self.live_state.get(ticker)

            if st is None or st["trade_date"] != trade_date:
                # Check if today's earlier bars were loaded from DB after restart.
                today_loaded = [b for b in hist if b["trade_date"] == trade_date]
                if today_loaded:
                    last_b = today_loaded[-1]
                    if last_b["bar_slot"] == bar_slot:
                        hist.pop()
                        prev_b = hist[-1] if (hist and hist[-1]["trade_date"] == trade_date) else None
                        base_vol = (prev_b["cum_volume"] or 0.0) if prev_b else (
                            max(0.0, (last_b["cum_volume"] or cum_vol) - (last_b["bar_lot"] * 100.0))
                        )
                        base_val = (prev_b["cum_value"] or 0.0) if prev_b else (
                            max(0.0, (last_b["cum_value"] or cum_val) - last_b["bar_value"])
                        )
                        open_p = last_b["open_price"] or price
                    else:
                        base_vol = last_b["cum_volume"] if last_b["cum_volume"] is not None else cum_vol
                        base_val = last_b["cum_value"] if last_b["cum_value"] is not None else cum_val
                        open_p = price
                else:
                    # At market open (09:00-09:02) cumulative starts from 0; mid-day cold start
                    # anchors baseline at current cumulative so earlier morning flow isn't dumped into 1 bar.
                    if hhmmss < 90200:
                        base_vol = 0.0
                        base_val = 0.0
                    else:
                        base_vol = cum_vol
                        base_val = cum_val
                    if bar_slot == "09:00" and daily_open is not None and daily_open > 0:
                        open_p = daily_open
                    else:
                        open_p = price

                st = {
                    "trade_date": trade_date,
                    "bar_slot": bar_slot,
                    "ticker": ticker,
                    "base_cum_vol": base_vol,
                    "base_cum_val": base_val,
                    "open_price": open_p,
                    "close_price": price,
                    "cum_volume": cum_vol,
                    "cum_value": cum_val,
                    "bar_lot": max(0.0, cum_vol - base_vol) / 100.0,
                    "bar_value": max(0.0, cum_val - base_val),
                    "last_saved_vol": None,
                }
                self.live_state[ticker] = st
            elif st["bar_slot"] != bar_slot:
                closed = {
                    "trade_date": st["trade_date"],
                    "bar_slot": st["bar_slot"],
                    "ticker": ticker,
                    "bar_lot": st["bar_lot"],
                    "bar_value": st["bar_value"],
                    "open_price": st["open_price"],
                    "close_price": st["close_price"],
                    "cum_volume": st["cum_volume"],
                    "cum_value": st["cum_value"],
                    "updated_at": now_iso,
                }
                hist.append(closed)
                dirty_bars.append(closed)

                base_vol = st["cum_volume"]
                base_val = st["cum_value"]
                st.update({
                    "bar_slot": bar_slot,
                    "base_cum_vol": base_vol,
                    "base_cum_val": base_val,
                    "open_price": price,
                    "close_price": price,
                    "cum_volume": cum_vol,
                    "cum_value": cum_val,
                    "bar_lot": max(0.0, cum_vol - base_vol) / 100.0,
                    "bar_value": max(0.0, cum_val - base_val),
                    "last_saved_vol": None,
                })
            else:
                st["cum_volume"] = max(st["cum_volume"], cum_vol)
                st["cum_value"] = max(st["cum_value"], cum_val)
                st["close_price"] = price
                if bar_slot == "09:00" and daily_open is not None and daily_open > 0:
                    st["open_price"] = daily_open
                st["bar_lot"] = max(0.0, st["cum_volume"] - st["base_cum_vol"]) / 100.0
                st["bar_value"] = max(0.0, st["cum_value"] - st["base_cum_val"])

            if st["last_saved_vol"] != st["cum_volume"]:
                st["last_saved_vol"] = st["cum_volume"]
                dirty_bars.append({
                    "trade_date": trade_date,
                    "bar_slot": bar_slot,
                    "ticker": ticker,
                    "bar_lot": st["bar_lot"],
                    "bar_value": st["bar_value"],
                    "open_price": st["open_price"],
                    "close_price": st["close_price"],
                    "cum_volume": st["cum_volume"],
                    "cum_value": st["cum_value"],
                    "updated_at": now_iso,
                })

            history_list = list(hist)
            prev_ma13_lot, live_ma13_lot, prev_ma13_value = self._compute_prev_and_live_ma(history_list, st["bar_lot"])
            ma_ratio = (
                live_ma13_lot / prev_ma13_lot
                if (prev_ma13_lot and prev_ma13_lot > 0 and live_ma13_lot is not None)
                else None
            )
            bar_ratio = (
                st["bar_lot"] / prev_ma13_lot
                if (prev_ma13_lot and prev_ma13_lot > 0)
                else None
            )
            today_closed_max = max(
                (b["bar_value"] for b in history_list if b.get("trade_date") == trade_date),
                default=0.0,
            )
            max_bar_value_today = max(today_closed_max, st["bar_value"])
            avg_13d = safe_number(row.get("Avg Value 13D", row.get("Avg Value 30D")))
            watchlist_5m_surge_ok = bool(self.watchlist_surge_today.get(ticker, False))
            if (
                not watchlist_5m_surge_ok
                and avg_13d is not None
                and avg_13d > 0
                and prev_ma13_lot is not None
                and prev_ma13_lot > 0
            ):
                if avg_13d < 10_000_000_000:
                    wl_mult = 5.0
                elif avg_13d <= 50_000_000_000:
                    wl_mult = 2.5
                else:
                    wl_mult = 1.25
                target_5m_val = (avg_13d / 20.0) * wl_mult
                if st["bar_value"] >= target_5m_val and bar_ratio is not None and bar_ratio >= wl_mult:
                    watchlist_5m_surge_ok = True
                    self.watchlist_surge_today[ticker] = True
                else:
                    for idx_b, b in enumerate(history_list):
                        if b.get("trade_date") != trade_date or idx_b < self.ma_period:
                            continue
                        b_prev_ma = sum(
                            history_list[k]["bar_lot"] for k in range(idx_b - self.ma_period, idx_b)
                        ) / self.ma_period
                        if b_prev_ma > 0 and b["bar_value"] >= target_5m_val and (b["bar_lot"] / b_prev_ma) >= wl_mult:
                            watchlist_5m_surge_ok = True
                            self.watchlist_surge_today[ticker] = True
                            break

            metrics[ticker] = {
                "bar_slot": bar_slot,
                "bar_lot": round(st["bar_lot"], 1),
                "bar_value_bio": round(st["bar_value"] / 1_000_000_000.0, 2),
                "max_bar_value_today": max_bar_value_today,
                "watchlist_5m_surge_ok": watchlist_5m_surge_ok,
                "prev_ma13_lot": round(prev_ma13_lot, 1) if prev_ma13_lot is not None else None,
                "prev_ma13_value_mio": round(prev_ma13_value / 1_000_000.0, 1) if prev_ma13_value is not None else None,
                "ma13_lot": round(live_ma13_lot, 1) if live_ma13_lot is not None else None,
                "ratio": round(ma_ratio, 2) if ma_ratio is not None else None,
                "bar_ratio": round(bar_ratio, 2) if bar_ratio is not None else None,
            }

            if (
                prev_ma13_lot is None
                or prev_ma13_lot <= 0
                or prev_ma13_value is None
                or prev_ma13_value < self.min_ma13_value_rp
                or live_ma13_lot is None
            ):
                continue

            val_ratio_13d = (
                st["cum_value"] / avg_13d
                if (avg_13d is not None and avg_13d > 0)
                else 0.0
            )
            value_ok = (
                st["cum_value"] > self.min_daily_value_rp
                and (
                    st["bar_value"] >= self.min_bar_value_rp
                    or (val_ratio_13d > self.bypass_avg13d_ratio and st["bar_value"] > 0)
                )
            )
            bar_open = st.get("open_price") or 0.0
            is_green = bar_open > 0 and price > bar_open
            ma_jump_ok = ma_ratio is not None and ma_ratio >= self.min_ratio

            prev_bar = history_list[-1]
            prev_bar_open = prev_bar.get("open_price") or 0.0
            prev_bar_close = prev_bar.get("close_price") or 0.0
            prev_bar_green = prev_bar_open > 0 and prev_bar_close > prev_bar_open
            prev_bar_surge_ok = prev_bar["bar_lot"] >= (self.min_bar_surge_ratio * prev_ma13_lot)
            cur_bar_surge_ok = bar_ratio is not None and bar_ratio >= self.min_bar_surge_ratio
            bar_surge_ok = prev_bar_green and prev_bar_surge_ok and cur_bar_surge_ok

            if (ma_jump_ok or bar_surge_ok) and value_ok and is_green:
                if self.last_alert_slot.get(ticker) == bar_slot:
                    continue
                last_sent = self.last_alert_at.get(ticker)
                if last_sent is not None and (now_dt - last_sent) < self.cooldown:
                    continue
                self.last_alert_slot[ticker] = bar_slot
                self.last_alert_at[ticker] = now_dt
                events.append({
                    "ticker": ticker,
                    "price": price,
                    "bar_slot": bar_slot,
                    "bar_lot": round(st["bar_lot"], 1),
                    "bar_value_bio": round(st["bar_value"] / 1_000_000_000.0, 2),
                    "bar_ratio": round(bar_ratio, 1) if bar_ratio is not None else 0.0,
                    "prev_ma13_lot": round(prev_ma13_lot, 1),
                    "ma13_lot": round(live_ma13_lot, 1),
                    "ma_ratio": round(ma_ratio, 1) if ma_ratio is not None else 0.0,
                    "val_ratio_13d": round(val_ratio_13d, 2) if val_ratio_13d > 0 else None,
                    "daily_value_bio": round(st["cum_value"] / 1_000_000_000.0, 2),
                })

        return {"events": events, "dirty_bars": dirty_bars, "metrics": metrics}
