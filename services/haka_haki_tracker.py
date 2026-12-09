"""Rolling 15-minute Value (vs Avg 30D) + Haka/Haki spike observer."""

from collections import deque
from datetime import datetime, timedelta

from services.scalping_rules import safe_number


class HakaHakiTracker:
    """Track per-ticker 5-minute Value surge, price confirmation, and Haka/Haki flow dominance."""

    def __init__(
        self,
        window_minutes=5,
        min_val_15m_pct=5.0,
        min_delta_value_rp=2_000_000_000.0,
        min_vol_surge_ratio=2.0,
        min_flow_dominance_pct=75.0,
        min_delta_haka=0.0,
        cooldown_seconds=300,
        initial_haki_counts=None,
    ):
        self.window = timedelta(minutes=window_minutes)
        self.min_val_15m_pct = float(min_val_15m_pct)
        self.min_delta_value_rp = float(min_delta_value_rp)
        self.min_vol_surge_ratio = float(min_vol_surge_ratio)
        self.min_flow_dominance_pct = float(min_flow_dominance_pct)
        self.min_delta_haka = float(min_delta_haka)
        self.cooldown = timedelta(seconds=cooldown_seconds)
        self.history = {}
        self.bucket_history = {}
        self.last_bucket_at = {}
        self.last_alert_at = {}
        self.haki_counts = {
            str(k).strip().upper(): int(v)
            for k, v in (initial_haki_counts or {}).items()
            if str(k).strip() and v
        }

    def reset(self):
        self.history.clear()
        self.bucket_history.clear()
        self.last_bucket_at.clear()
        self.last_alert_at.clear()
        self.haki_counts.clear()

    def required_delta_value_rp(self, now_dt):
        """Return flat minimum delta value (default 2B) over the rolling window."""
        return self.min_delta_value_rp

    def update(self, rows, watchlist_tickers=None, active_buys=None, now_dt=None):
        """
        Update rolling snapshots for all passed rows (e.g. today_rows) and emit
        spike alerts for tickers in watchlist_tickers (or all rows if None).
        """
        now_dt = now_dt or datetime.now().astimezone()
        now_iso = now_dt.isoformat(timespec="seconds")
        active_buys = active_buys or {}
        watch_set = (
            {str(t).strip().upper() for t in watchlist_tickers}
            if watchlist_tickers is not None
            else None
        )
        cutoff = now_dt - self.window

        metrics = {}
        events = []
        haka_watchlist_tickers = set()

        for row in rows:
            ticker = str(row.get("Ticker", "")).strip().upper()
            if not ticker:
                continue

            val = safe_number(row.get("Value"))
            if val is None:
                val_bio = safe_number(row.get("Value (Bio)"))
                val = val_bio * 1_000_000_000 if val_bio is not None else None
            avg_13d = safe_number(row.get("Avg Value 13D", row.get("Avg Value 30D")))
            haka = safe_number(row.get("Haka/Haki %"))
            price = safe_number(row.get("Last Price", row.get("Close")))

            if val is None or haka is None:
                continue

            buf = self.history.setdefault(ticker, deque())
            buf.append((now_dt, val, haka, price or 0.0))

            while len(buf) > 1 and buf[1][0] <= cutoff:
                buf.popleft()

            base_dt, base_val, base_haka, base_price = buf[0]
            elapsed_sec = (now_dt - base_dt).total_seconds()

            delta_val = max(0.0, val - base_val)
            delta_val_bio = delta_val / 1_000_000_000.0
            val_15m_pct = (delta_val / avg_13d * 100.0) if (avg_13d is not None and avg_13d > 0) else 0.0
            delta_haka = haka - base_haka

            buckets = self.bucket_history.setdefault(ticker, deque(maxlen=12))
            vol_surge_ratio = None
            if len(buckets) >= 3:
                avg_prev_bucket = sum(buckets) / len(buckets)
                if avg_prev_bucket > 0:
                    vol_surge_ratio = delta_val / avg_prev_bucket

            bucket_step_sec = max(60.0, self.window.total_seconds())
            if elapsed_sec >= bucket_step_sec * 0.9:
                prev_bt = self.last_bucket_at.get(ticker)
                if prev_bt is None or (now_dt - prev_bt).total_seconds() >= bucket_step_sec:
                    buckets.append(delta_val)
                    self.last_bucket_at[ticker] = now_dt

            # Hitung estimasi nilai Haka & Haki dalam jendela waktu terakhir dari rasio kumulatif (Aux2 = Haka/Haki)
            r_now = max(0.0, haka / 100.0)
            r_prev = max(0.0, base_haka / 100.0)
            haka_val_now = val * (r_now / (1.0 + r_now))
            haki_val_now = val * (1.0 / (1.0 + r_now))
            haka_val_prev = base_val * (r_prev / (1.0 + r_prev))
            haki_val_prev = base_val * (1.0 / (1.0 + r_prev))
            haka_val_15m_bio = (haka_val_now - haka_val_prev) / 1_000_000_000.0
            haki_val_15m_bio = (haki_val_now - haki_val_prev) / 1_000_000_000.0

            pos_flow_total = max(0.0, haka_val_15m_bio) + max(0.0, haki_val_15m_bio)
            haka_share_pct = (
                max(0.0, haka_val_15m_bio) / pos_flow_total * 100.0
                if pos_flow_total > 0 else 0.0
            )
            haki_share_pct = (
                max(0.0, haki_val_15m_bio) / pos_flow_total * 100.0
                if pos_flow_total > 0 else 0.0
            )
            surge_ok = vol_surge_ratio is None or vol_surge_ratio >= self.min_vol_surge_ratio

            signal = ""
            required_delta_val = self.required_delta_value_rp(now_dt)
            if (
                elapsed_sec >= 60
                and avg_13d is not None
                and avg_13d > 0
                and val_15m_pct >= self.min_val_15m_pct
                and delta_val >= required_delta_val
                and surge_ok
            ):
                if (
                    price is not None
                    and base_price > 0
                    and price > base_price
                    and delta_haka > self.min_delta_haka
                    and haka_share_pct > self.min_flow_dominance_pct
                ):
                    signal = "HAKA_SPIKE"
                    haka_watchlist_tickers.add(ticker)
                elif (
                    price is not None
                    and base_price > 0
                    and price <= base_price
                    and delta_haka < -self.min_delta_haka
                    and haki_share_pct > self.min_flow_dominance_pct
                ):
                    signal = "HAKI_SPIKE"

            metrics[ticker] = {
                "val_15m_pct": round(val_15m_pct, 2),
                "delta_value_bio": round(delta_val_bio, 2),
                "vol_surge_ratio": round(vol_surge_ratio, 2) if vol_surge_ratio is not None else None,
                "haka_now": round(haka, 2),
                "delta_haka": round(delta_haka, 2),
                "haka_val_15m_bio": round(haka_val_15m_bio, 2),
                "haki_val_15m_bio": round(haki_val_15m_bio, 2),
                "haka_share_pct": round(haka_share_pct, 1),
                "signal": signal,
            }

            is_watched = watch_set is None or ticker in watch_set or ticker in active_buys
            if signal and is_watched:
                last_sent = self.last_alert_at.get((ticker, signal))
                if last_sent is None or (now_dt - last_sent) >= self.cooldown:
                    self.last_alert_at[(ticker, signal)] = now_dt
                    if signal == "HAKI_SPIKE":
                        self.haki_counts[ticker] = self.haki_counts.get(ticker, 0) + 1
                    events.append({
                        "event_time": now_iso,
                        "ticker": ticker,
                        "signal_type": signal,
                        "price": price,
                        "base_price": base_price,
                        "val_15m_pct": round(val_15m_pct, 2),
                        "delta_value_bio": round(delta_val_bio, 2),
                        "vol_surge_ratio": round(vol_surge_ratio, 2) if vol_surge_ratio is not None else None,
                        "haka_now": round(haka, 2),
                        "haka_prev": round(base_haka, 2),
                        "delta_haka": round(delta_haka, 2),
                        "haka_val_15m_bio": round(haka_val_15m_bio, 2),
                        "haki_val_15m_bio": round(haki_val_15m_bio, 2),
                        "haka_share_pct": round(haka_share_pct, 1),
                        "in_buy_list": 1 if ticker in active_buys else 0,
                    })

        return {
            "metrics": metrics,
            "events": events,
            "haka_watchlist_tickers": haka_watchlist_tickers,
            "haki_counts": dict(self.haki_counts),
        }
