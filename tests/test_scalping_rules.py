import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from core.buy_list_engine import BuyListEngine
from core.database import (
    close_session_buy_sell_episodes,
    get_daily_statistics_summary,
    initialize_database,
    purge_daily_scan_data,
    save_buy_sell_events,
    save_events,
    save_scan_snapshot,
)
from core.state_engine import StateEngine
from services.scalping_rules import (
    compute_avg_price,
    compute_bow_buy_levels,
    compute_sell_levels,
    floor_idx_price,
    step_up_idx_ticks,
)


class ScalpingRulesAndBuyListTests(unittest.TestCase):
    def test_bei_tick_floor_and_step_up(self):
        self.assertEqual(floor_idx_price(1577.5), 1575.0)
        self.assertEqual(floor_idx_price(199.9), 199.0)
        self.assertEqual(floor_idx_price(499.9), 498.0)
        self.assertEqual(step_up_idx_ticks(1577.5, 3), 1590.0)
        self.assertEqual(step_up_idx_ticks(198.0, 3), 202.0)  # 198 -> 199 -> 200 -> 202

    def test_bow_buy_levels_respect_3_ticks_and_2pct_cap(self):
        # Range 100 - 102 -> trigger_upper = 101 (102 is BOW, 100/101 is BUY!)
        res_top = compute_bow_buy_levels(102, 100)
        self.assertEqual(res_top["buy_lower"], 100.0)
        self.assertEqual(res_top["buy_upper"], 102.0)
        self.assertEqual(res_top["trigger_upper"], 101.0)
        self.assertFalse(res_top["is_buy"])
        self.assertEqual(res_top["buy_status"], "BOW")

        res_fill = compute_bow_buy_levels(101, 100)
        self.assertTrue(res_fill["is_buy"])
        self.assertEqual(res_fill["buy_status"], "BUY")

        # At 1577.5, floor=1575, +3 ticks=1590 -> trigger_upper=1585
        res = compute_bow_buy_levels(1585, 1577.5)
        self.assertEqual(res["buy_lower"], 1575.0)
        self.assertEqual(res["buy_upper"], 1590.0)
        self.assertEqual(res["buy_status"], "BUY")
        self.assertTrue(res["is_buy"])

        # Above trigger_upper -> BOW
        bow = compute_bow_buy_levels(1590, 1577.5)
        self.assertEqual(bow["buy_status"], "BOW")
        self.assertEqual(bow["bow_range"], "1,575 - 1,590")

        # Small price 60: +3 ticks=63 (+5%) capped by +2% = floor(61.2) = 61 -> trigger_upper = 60
        small = compute_bow_buy_levels(60, 60)
        self.assertEqual(small["buy_lower"], 60.0)
        self.assertEqual(small["buy_upper"], 61.0)
        self.assertTrue(small["is_buy"])

    def test_sell_levels_rounded_down_to_bei_ticks(self):
        # High=1650, Low=1550 -> range=100.
        # Warning: 1650 - 33.33 = 1616.67 -> floor 1615
        # Trailing: 1650 - 50 = 1600 -> floor 1600
        # SL from buy=1590: 1590 * 0.97 = 1542.3 -> floor 1540
        ok = compute_sell_levels(1620, 1650, 1550, buy_price=1590)
        self.assertEqual(ok["sl_price"], 1540.0)
        self.assertEqual(ok["warning_price"], 1615.0)
        self.assertEqual(ok["trailing_price"], 1600.0)
        self.assertEqual(ok["warning_status"], "OK")

        warn = compute_sell_levels(1610, 1650, 1550, buy_price=1590)
        self.assertTrue(warn["is_warning_sell"])
        self.assertFalse(warn["is_trailing_sell"])

        trail = compute_sell_levels(1600, 1650, 1550, buy_price=1590)
        self.assertTrue(trail["is_trailing_sell"])

        sl = compute_sell_levels(1540, 1650, 1550, buy_price=1590)
        self.assertTrue(sl["is_sl"])

    def test_avg_price_uses_openint_with_median_fallback(self):
        self.assertEqual(compute_avg_price({"Avg Price": 1580, "Median Price": 1570}), 1580.0)
        self.assertEqual(compute_avg_price({"OpenInt": 1585, "Median Price": 1570}), 1585.0)
        self.assertEqual(compute_avg_price({"OpenInt": 0, "Median Price": 1570}), 1570.0)

    def test_buy_list_lifecycle_independent_of_filter_except_sl(self):
        state = StateEngine()
        buy_list = BuyListEngine()

        # Trailing sell only active when High >= Avg * 1.05
        inactive = compute_sell_levels(1570, 1600, 1550, buy_price=1590, avg_price=1580)
        self.assertFalse(inactive["trailing_active"])
        self.assertFalse(inactive["is_trailing_sell"])
        self.assertFalse(inactive["is_warning_sell"])
        self.assertIsNone(inactive["trailing_price"])

        # Active when High >= 1580 * 1.05 = 1659 -> High=1660
        active = compute_sell_levels(1600, 1660, 1550, buy_price=1590, avg_price=1580)
        self.assertTrue(active["trailing_active"])
        self.assertTrue(active["is_trailing_sell"])

        row_in = {
            "Ticker": "UNVR",
            "Last Price": "1585",
            "Avg Price": "1580",
            "DEBUG Daily High": "1600",
            "DEBUG Daily Low": "1550",
            "Value": "6000000000",
            "EXIT": "0",
        }
        t_day = datetime(2026, 12, 9, 10, 0, 0).astimezone()
        events = state.update([row_in])
        buy_ev = buy_list.update(events["current"], {"UNVR": row_in}, now_dt=t_day)
        self.assertEqual(len(buy_ev["new_buys"]), 1)
        self.assertIn("UNVR", state.previous_map)
        self.assertIn("UNVR", buy_list.active_buys)

        # Price moves >= 5% above buy_price (1585 * 1.05 = 1664.25 -> 1665) then pulls back to trailing sell (1605)
        row_peak = dict(row_in, **{"DEBUG Daily High": "1665", "Last Price": "1665"})
        events_peak = state.update([row_peak])
        buy_ev_peak = buy_list.update(events_peak["current"], {"UNVR": row_peak}, now_dt=t_day)
        self.assertEqual(buy_ev_peak["sells"], [])

        row_trail = dict(row_in, **{"DEBUG Daily High": "1665", "Last Price": "1605"})
        events2 = state.update([row_trail])
        buy_ev2 = buy_list.update(events2["current"], {"UNVR": row_trail}, now_dt=t_day)
        self.assertEqual(len(buy_ev2["sells"]), 1)
        self.assertEqual(buy_ev2["sells"][0]["sell_reason"], "TRAILING_SELL")
        self.assertNotIn("UNVR", buy_list.active_buys)
        self.assertIn("UNVR", state.previous_map)

        # New buy on another ticker then -3% SL removes from BOTH Buy List and Scalping Filter List!
        row_sl_entry = {
            "Ticker": "TLKM",
            "Last Price": "1585",
            "Avg Price": "1580",
            "DEBUG Daily High": "1600",
            "DEBUG Daily Low": "1550",
            "Value": "6000000000",
            "EXIT": "0",
        }
        events3 = state.update([row_trail, row_sl_entry])
        buy_ev3 = buy_list.update(events3["current"], {"UNVR": row_trail, "TLKM": row_sl_entry}, now_dt=t_day)
        self.assertEqual(len(buy_ev3["new_buys"]), 1)
        self.assertEqual(buy_ev3["new_buys"][0]["ticker"], "TLKM")

        row_sl = dict(row_sl_entry, **{"Last Price": "1535"})  # <= floor(1585*0.97=1537.45)=1535
        events4 = state.update([row_trail, row_sl])
        buy_ev4 = buy_list.update(events4["current"], {"UNVR": row_trail, "TLKM": row_sl}, now_dt=t_day)
        self.assertIn("TLKM", buy_ev4["stoploss_tickers"])
        forced = state.force_exit_tickers(buy_ev4["stoploss_tickers"], {"TLKM": row_sl})
        self.assertEqual(len(forced), 1)
        self.assertNotIn("TLKM", state.previous_map)

    def test_daily_stats_and_daily_scan_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            initialize_database(db_path)
            now = datetime(2026, 11, 25, 16, 15, 0).astimezone()
            today_str = now.strftime("%Y-%m-%d")

            from unittest.mock import patch
            with patch("core.database.DATABASE_FILE", db_path):
                save_scan_snapshot(
                    [{"Ticker": "UNVR", "Last Price": "1590", "Date/Time": today_str}],
                    scan_time=now,
                    today_tickers={"UNVR"},
                    active_before=set(),
                    candidate_tickers={"UNVR"},
                    events={"new_in": [], "re_entry": [], "out": [], "current": []},
                )
            save_buy_sell_events(
                {
                    "new_buys": [{
                        "ticker": "UNVR",
                        "buy_time": f"{today_str}T09:20:00+07:00",
                        "buy_price": 1590.0,
                        "highest_since_buy": 1620.0,
                        "lowest_since_buy": 1580.0,
                        "filter_entry_price": 1585.0,
                        "filter_entry_time": f"{today_str}T09:15:00+07:00",
                    }],
                    "sells": [{
                        "ticker": "UNVR",
                        "buy_price": 1590.0,
                        "sell_time": f"{today_str}T09:45:00+07:00",
                        "sell_price": 1610.0,
                        "sell_reason": "TRAILING_SELL",
                        "return_pct": (1610.0 / 1590.0 - 1) * 100,
                        "duration_seconds": 1500.0,
                        "highest_since_buy": 1620.0,
                        "lowest_since_buy": 1580.0,
                    }],
                },
                database_file=db_path,
            )

            stats = get_daily_statistics_summary(target_date=today_str, database_file=db_path)
            self.assertIn("Buy-Sell List", stats["telegram_text"])
            self.assertIn("Scalping Filter List", stats["telegram_text"])

            purge_res = purge_daily_scan_data(target_date=today_str, run_vacuum=False, database_file=db_path)
            self.assertEqual(purge_res["status"], "SUCCESS")
            self.assertEqual(purge_res["runs_deleted"], 1)

    def test_haka_haki_tracker_detects_15m_value_vs_avg30d_and_haka_spike(self):
        from datetime import timedelta
        from services.haka_haki_tracker import HakaHakiTracker

        tracker = HakaHakiTracker()
        t0 = datetime(2026, 11, 25, 10, 0, 0).astimezone()
        res0 = tracker.update([{
            "Ticker": "BRMS",
            "Last Price": 310,
            "Value": 5_000_000_000,
            "Avg Value 30D": 10_000_000_000,
            "Haka/Haki %": 126.0,
        }], now_dt=t0)
        self.assertEqual(res0["events"], [])

        # 5 minutes later: +3.64B value (36.4% of 10B Avg 30D), Haka jumps 126% -> 185% (>75% flow share)
        t1 = t0 + timedelta(minutes=5)
        res1 = tracker.update([{
            "Ticker": "BRMS",
            "Last Price": 314,
            "Value": 8_640_000_000,
            "Avg Value 30D": 10_000_000_000,
            "Haka/Haki %": 185.0,
        }], now_dt=t1)
        self.assertEqual(len(res1["events"]), 1)
        self.assertEqual(res1["events"][0]["signal_type"], "HAKA_SPIKE")
        self.assertAlmostEqual(res1["events"][0]["val_15m_pct"], 36.4, places=1)
        self.assertAlmostEqual(
            res1["events"][0]["haka_val_15m_bio"] + res1["events"][0]["haki_val_15m_bio"],
            res1["events"][0]["delta_value_bio"],
            places=2,
        )

        # Drop from 300% -> 120% with flat/down price triggers HAKI_SPIKE (>75% Haki flow)
        t2 = t1 + timedelta(minutes=2)
        tracker.update([{
            "Ticker": "IRSX",
            "Last Price": 228,
            "Value": 5_000_000_000,
            "Avg Value 30D": 10_000_000_000,
            "Haka/Haki %": 300.0,
        }], now_dt=t1)
        res_irsx = tracker.update([{
            "Ticker": "IRSX",
            "Last Price": 224,
            "Value": 7_500_000_000,
            "Avg Value 30D": 10_000_000_000,
            "Haka/Haki %": 120.0,
        }], now_dt=t2)
        self.assertEqual(len(res_irsx["events"]), 1)
        self.assertEqual(res_irsx["events"][0]["signal_type"], "HAKI_SPIKE")

    def test_state_engine_limits_reentry_to_once_per_day(self):
        state = StateEngine()
        base = {"Ticker": "OPMS", "Last Price": "90", "Value": "5000000000", "EXIT": "0"}

        # 1. First entry -> NEW IN
        ev1 = state.update([base])
        self.assertEqual(len(ev1["new_in"]), 1)
        self.assertEqual(len(ev1["current"]), 1)

        # 2. First exit -> OUT
        ev2 = state.update([dict(base, EXIT="1")])
        self.assertEqual(len(ev2["out"]), 1)
        self.assertEqual(len(ev2["current"]), 0)

        # 3. Second entry -> RE-ENTRY (allowed 1x)
        ev3 = state.update([base])
        self.assertEqual(len(ev3["re_entry"]), 1)
        self.assertEqual(len(ev3["current"]), 1)

        # 4. Second exit -> OUT
        ev4 = state.update([dict(base, EXIT="1")])
        self.assertEqual(len(ev4["out"]), 1)
        self.assertEqual(len(ev4["current"]), 0)

        # 5. Third entry attempt -> IGNORED
        ev5 = state.update([base])
        self.assertEqual(len(ev5["new_in"]), 0)
        self.assertEqual(len(ev5["re_entry"]), 0)
        self.assertEqual(len(ev5["current"]), 0)

    def test_intraday_glitch_guard_blocks_stale_trin_regression(self):
        from datetime import date
        from services.scalping_rules import IntradayGlitchGuard

        guard = IntradayGlitchGuard()
        buy_engine = BuyListEngine()
        d = date(2026, 11, 27)

        normal_row = {
            "Ticker": "TRIN",
            "Last Price": "183.00",
            "Avg Price": "176.38",
            "DEBUG Daily High": "189.00",
            "DEBUG Daily Low": "160.00",
            "Value": "25198843904.00",
            "EXIT": "0",
        }
        rows1, glitch1 = guard.sanitize([normal_row], trade_date=d)
        self.assertEqual(glitch1, [])
        res1 = buy_engine.update(rows1)
        self.assertEqual(res1["new_buys"], [])

        # Glitch scan: High drops 189 -> 175 and Value drops 25.20B -> 10.23B, Last=170, Avg=169.08
        glitch_row = {
            "Ticker": "TRIN",
            "Last Price": "170.00",
            "Avg Price": "169.08",
            "DEBUG Daily High": "175.00",
            "DEBUG Daily Low": "160.00",
            "Value": "10225782784.00",
            "EXIT": "0",
        }
        rows2, glitch2 = guard.sanitize([glitch_row], trade_date=d)
        self.assertEqual(len(glitch2), 1)
        self.assertEqual(glitch2[0][0], "TRIN")
        self.assertEqual(rows2[0]["Last Price"], "183.00")
        res2 = buy_engine.update(rows2)
        self.assertEqual(res2["new_buys"], [])

    def test_buy_list_blocks_rebuy_same_day_after_trailing_sell(self):
        engine = BuyListEngine()
        t_day = datetime(2026, 12, 9, 10, 0, 0).astimezone()
        # 1. Entry BUY @ 775 (BOW 770 - 785, avg 770)
        res1 = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "775",
            "Avg Price": "770",
            "DEBUG Daily High": "785",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(len(res1["new_buys"]), 1)

        # 2. Position itself rallies >= +5% (815 >= 775*1.05) then pulls back to breakeven 775 -> TRAILING_SELL
        res_peak = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "815",
            "Avg Price": "770",
            "DEBUG Daily High": "815",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(res_peak["sells"], [])

        res2 = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "775",
            "Avg Price": "770",
            "DEBUG Daily High": "815",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(len(res2["sells"]), 1)
        self.assertEqual(res2["sells"][0]["sell_reason"], "TRAILING_SELL")
        self.assertGreaterEqual(res2["sells"][0]["return_pct"], 0.0)
        self.assertIn("BRPT", engine.blocked_tickers)

        # 3. Price stays at 775 inside BOW -> MUST NOT re-buy
        res3 = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "775",
            "Avg Price": "770",
            "DEBUG Daily High": "815",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(res3["new_buys"], [])
        self.assertEqual(res3["current"], [])

    def test_trailing_sell_requires_5pct_from_buy_and_locks_breakeven(self):
        engine = BuyListEngine()
        t_day = datetime(2026, 12, 9, 10, 0, 0).astimezone()
        # Daily High (810) is already >= Avg (770) * 1.05, but we just bought at 780.
        # Trailing must NOT be active yet and must NOT sell at 770.
        res_buy = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "780",
            "Avg Price": "770",
            "DEBUG Daily High": "810",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(len(res_buy["new_buys"]), 1)
        self.assertIsNone(res_buy["new_buys"][0]["trailing_price"])

        res_dip = engine.update([{
            "Ticker": "BRPT",
            "Last Price": "770",
            "Avg Price": "770",
            "DEBUG Daily High": "810",
            "DEBUG Daily Low": "730",
            "EXIT": "0",
        }], now_dt=t_day)
        self.assertEqual(res_dip["sells"], [])
        self.assertEqual(len(res_dip["current"]), 1)

    def test_buy_list_ignores_exit1_and_sells_on_haki_spike(self):
        engine = BuyListEngine()
        t_day = datetime(2026, 12, 9, 10, 0, 0).astimezone()
        row = {
            "Ticker": "UNVR",
            "Last Price": "1585",
            "Avg Price": "1580",
            "DEBUG Daily High": "1600",
            "DEBUG Daily Low": "1550",
            "EXIT": "0",
        }
        res_buy = engine.update([row], {"UNVR": row}, now_dt=t_day)
        self.assertEqual(len(res_buy["new_buys"]), 1)

        # EXIT=1 removes UNVR from filter_rows, but BuyList must keep it open
        row_exit1 = dict(row, EXIT="1", **{"Last Price": "1570"})
        res_hold = engine.update([], {"UNVR": row_exit1}, now_dt=t_day)
        self.assertEqual(res_hold["sells"], [])
        self.assertEqual(len(res_hold["current"]), 1)

        # HAKI_SPIKE triggers HAKI_SPIKE sell and blocks same-day re-buy
        res_haki = engine.update([], {"UNVR": row_exit1}, now_dt=t_day, haki_tickers={"UNVR"})
        self.assertEqual(len(res_haki["sells"]), 1)
        self.assertEqual(res_haki["sells"][0]["sell_reason"], "HAKI_SPIKE")
        self.assertEqual(res_haki["current"], [])
        self.assertIn("UNVR", engine.blocked_tickers)

    def test_haka_tracker_uses_5m_5pct_and_2b_flat(self):
        from datetime import timedelta
        from services.haka_haki_tracker import HakaHakiTracker

        tracker = HakaHakiTracker()
        t0 = datetime(2026, 12, 1, 9, 10, 0).astimezone()
        tracker.update([{"Ticker": "ANTM", "Last Price": 1500, "Value": 5_000_000_000, "Avg Value 13D": 40_000_000_000, "Haka/Haki %": 120.0}], now_dt=t0)
        # +1.8B (4.5% of 40B < 5% and < 2B) -> must NOT trigger
        res_low = tracker.update([{"Ticker": "ANTM", "Last Price": 1510, "Value": 6_800_000_000, "Avg Value 13D": 40_000_000_000, "Haka/Haki %": 140.0}], now_dt=t0 + timedelta(minutes=2))
        self.assertEqual(res_low["events"], [])

        # +2.2B total (5.5% of 40B >= 5% and >= 2B) with 120% -> 140% (<75% flow) -> must NOT trigger
        res_mid = tracker.update([{"Ticker": "ANTM", "Last Price": 1520, "Value": 7_200_000_000, "Avg Value 13D": 40_000_000_000, "Haka/Haki %": 140.0}], now_dt=t0 + timedelta(minutes=3))
        self.assertEqual(res_mid["events"], [])

        # +2.4B total (6.0% of 40B >= 5% and >= 2B) with >75% Haka flow -> triggers
        res_ok = tracker.update([{"Ticker": "ANTM", "Last Price": 1530, "Value": 7_400_000_000, "Avg Value 13D": 40_000_000_000, "Haka/Haki %": 180.0}], now_dt=t0 + timedelta(minutes=4))
        self.assertEqual(len(res_ok["events"]), 1)
        self.assertEqual(res_ok["events"][0]["signal_type"], "HAKA_SPIKE")

    def test_volume_surge_tracker_2bar_explosion_and_2day_persistence(self):
        from core.database import initialize_database, load_recent_5m_bars, prune_intraday_5m_bars, save_intraday_5m_bars
        from services.volume_surge_tracker import VolumeSurgeTracker

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_bars.db"
            initialize_database(db_path)

            # Seed 13 bars from Day 1 (2026-11-30) and 13 bars from Day -1 (2026-11-27)
            seed_bars = []
            for d in ("2026-11-27", "2026-11-30"):
                for i in range(13):
                    slot = f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}"
                    seed_bars.append({
                        "trade_date": d,
                        "bar_slot": slot,
                        "ticker": "TMPO",
                        "bar_lot": 4000.0,
                        "bar_value": 160_000_000.0,
                        "open_price": 244.0,
                        "close_price": 246.0,
                        "cum_volume": (i + 1) * 400_000.0,
                        "cum_value": (i + 1) * 100_000_000.0,
                    })
            save_intraday_5m_bars(seed_bars, database_file=db_path)

            loaded = load_recent_5m_bars(days=2, database_file=db_path)
            tracker = VolumeSurgeTracker(initial_bars=loaded)

            # Day 2 (2026-12-01) at 09:00: MA13 prev = 4,000 lot.
            # Spike bar = 60,000 lot -> live MA13 = (12*4000 + 60000)/13 = 8,307.7 (>2x 4000), >=2B, green 246->252 -> FIRES!
            t0_bar1 = datetime(2026, 12, 1, 9, 0, 30).astimezone()
            tracker.update([{
                "Ticker": "TMPO",
                "Last Price": 246.0,
                "Daily Volume": 100_000.0,
                "Value": 24_600_000.0,
            }], now_dt=t0_bar1)
            t1 = datetime(2026, 12, 1, 9, 1, 0).astimezone()
            res1 = tracker.update([{
                "Ticker": "TMPO",
                "Last Price": 252.0,
                "Daily Volume": 6_000_000.0,
                "Value": 2_500_000_000.0,
            }], now_dt=t1)
            self.assertEqual(len(res1["events"]), 1)
            ev = res1["events"][0]
            self.assertEqual(ev["ticker"], "TMPO")
            self.assertEqual(ev["bar_slot"], "09:00")
            self.assertGreaterEqual(ev["ma_ratio"], 2.0)
            save_intraday_5m_bars(res1["dirty_bars"], database_file=db_path)

            # Prune keep_days=2 removes 2026-11-27, keeping 2026-11-30 and 2026-12-01
            deleted = prune_intraday_5m_bars(keep_days=2, database_file=db_path)
            self.assertEqual(deleted, 13)
            remaining = load_recent_5m_bars(days=5, database_file=db_path)
            self.assertEqual(sorted({b["trade_date"] for b in remaining}), ["2026-11-30", "2026-12-01"])

    def test_volume_surge_allows_sub_2b_bars_when_value_exceeds_3x_avg13d(self):
        from services.volume_surge_tracker import VolumeSurgeTracker

        seed_bars = [
            {
                "trade_date": "2026-12-01",
                "bar_slot": f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}",
                "ticker": "FPNI",
                "bar_lot": 778.0,
                "bar_value": 155_000_000.0,
                "open_price": 420.0,
                "close_price": 424.0,
            }
            for i in range(13)
        ]
        tracker = VolumeSurgeTracker(initial_bars=seed_bars)

        # Sub-1B daily value (0.90B) must be blocked even when > 3x Avg13D (200M) and MA13 >= 2x
        t_sub1b = VolumeSurgeTracker(initial_bars=seed_bars)
        t_sub1b.update([{
            "Ticker": "FPNI",
            "Last Price": 420.0,
            "Daily Volume": 1_000_000.0,
            "Value": 420_000_000.0,
            "Avg Value 13D": 200_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 40, 10).astimezone())
        res_sub1b = t_sub1b.update([{
            "Ticker": "FPNI",
            "Last Price": 440.0,
            "Daily Volume": 2_200_000.0,
            "Value": 900_000_000.0,
            "Avg Value 13D": 200_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 44, 0).astimezone())
        self.assertEqual(res_sub1b["events"], [])

        # Red (close < open) or flat/doji (close == open) candles must be blocked strictly
        t_flat = VolumeSurgeTracker(initial_bars=seed_bars)
        t_flat.update([{
            "Ticker": "FPNI",
            "Last Price": 440.0,
            "Daily Volume": 3_400_000.0,
            "Value": 1_450_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 40, 10).astimezone())
        res_flat = t_flat.update([{
            "Ticker": "FPNI",
            "Last Price": 440.0,
            "Daily Volume": 4_579_300.0,
            "Value": 1_960_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 44, 0).astimezone())
        self.assertEqual(res_flat["events"], [])

        res_red = t_flat.update([{
            "Ticker": "FPNI",
            "Last Price": 438.0,
            "Daily Volume": 5_000_000.0,
            "Value": 2_200_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 44, 30).astimezone())
        self.assertEqual(res_red["events"], [])

        # Bar 13:40: +11,793 lot (live MA13 = (12*778 + 11793)/13 = 1,625 -> 2.09x prev 778),
        # Val=0.51B (<2B), Daily=1.96B (>1B & >3x 0.28B Avg13D), green 428->440 -> FIRES!
        tracker.update([{
            "Ticker": "FPNI",
            "Last Price": 428.0,
            "Daily Volume": 3_400_000.0,
            "Value": 1_450_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 40, 10).astimezone())
        res = tracker.update([{
            "Ticker": "FPNI",
            "Last Price": 440.0,
            "Daily Volume": 4_579_300.0,
            "Value": 1_960_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 13, 44, 0).astimezone())
        self.assertEqual(len(res["events"]), 1)
        self.assertEqual(res["events"][0]["ticker"], "FPNI")
        self.assertGreater(res["events"][0]["val_ratio_13d"], 3.0)
        self.assertGreaterEqual(res["events"][0]["ma_ratio"], 2.0)

        # Low MA13 value (< 75M Rp) must be blocked even when bar_lot > 100 and > 3x Avg13D
        low_bars = [
            {
                "trade_date": "2026-12-01",
                "bar_slot": f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}",
                "ticker": "TINY",
                "bar_lot": 500.0,
                "bar_value": 50_000_000.0,
                "open_price": 100.0,
                "close_price": 102.0,
            }
            for i in range(13)
        ]
        t_low = VolumeSurgeTracker(initial_bars=low_bars)
        t_low.update([{"Ticker": "TINY", "Last Price": 100.0, "Daily Volume": 10_000.0, "Value": 1_000_000.0, "Avg Value 13D": 100_000_000.0}], now_dt=datetime(2026, 12, 2, 9, 0, 30).astimezone())
        res_low = t_low.update([{"Ticker": "TINY", "Last Price": 110.0, "Daily Volume": 4_000_000.0, "Value": 430_000_000.0, "Avg Value 13D": 100_000_000.0}], now_dt=datetime(2026, 12, 2, 9, 2, 0).astimezone())
        self.assertEqual(res_low["events"], [])

        # Bar surge 1.75x requires 2 consecutive green candles >= 1.75x prev_ma13_lot
        # and fires immediately on the 2nd live bar before 5-minute close.
        bar2c_seed = [
            {
                "trade_date": "2026-12-01",
                "bar_slot": f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}",
                "ticker": "SUPA",
                "bar_lot": 4000.0,
                "bar_value": 160_000_000.0,
                "open_price": 400.0,
                "close_price": 404.0,
            }
            for i in range(13)
        ]
        t_2c = VolumeSurgeTracker(initial_bars=bar2c_seed)
        # Bar 1 (15:25): +8,000 lot (2.0x >= 1.75x, ma_ratio = 1.08x < 2.0x), green 410->418.
        # Only 1 candle so far -> must NOT fire yet!
        t_2c.update([{
            "Ticker": "SUPA",
            "Last Price": 410.0,
            "Daily Volume": 10_000_000.0,
            "Value": 4_100_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 25, 10).astimezone())
        res_c1 = t_2c.update([{
            "Ticker": "SUPA",
            "Last Price": 418.0,
            "Daily Volume": 10_800_000.0,
            "Value": 6_200_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 29, 0).astimezone())
        self.assertEqual(res_c1["events"], [])

        # Bar 2 (15:30): closes 15:25 bar into hist, starts 15:30 live bar at 420 -> +7,600 lot
        # (bar_ratio ~ 1.76x >= 1.75x, ma_ratio < 2.0x), green 420->428, bar_val = 2.1B -> FIRES immediately at 15:31!
        t_2c.update([{
            "Ticker": "SUPA",
            "Last Price": 420.0,
            "Daily Volume": 10_800_000.0,
            "Value": 6_200_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 30, 10).astimezone())
        res_c2 = t_2c.update([{
            "Ticker": "SUPA",
            "Last Price": 428.0,
            "Daily Volume": 11_560_000.0,
            "Value": 8_300_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 31, 0).astimezone())
        self.assertEqual(len(res_c2["events"]), 1)
        self.assertGreaterEqual(res_c2["events"][0]["bar_ratio"], 1.75)
        self.assertLess(res_c2["events"][0]["ma_ratio"], 2.0)

        # If candle 1 was RED (close < open), candle 2 green >= 1.75x must NOT fire via bar_surge
        t_red1 = VolumeSurgeTracker(initial_bars=bar2c_seed)
        t_red1.update([{
            "Ticker": "SUPA",
            "Last Price": 418.0,
            "Daily Volume": 10_000_000.0,
            "Value": 4_100_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 25, 10).astimezone())
        t_red1.update([{
            "Ticker": "SUPA",
            "Last Price": 414.0,
            "Daily Volume": 10_800_000.0,
            "Value": 6_200_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 29, 0).astimezone())
        t_red1.update([{
            "Ticker": "SUPA",
            "Last Price": 414.0,
            "Daily Volume": 10_800_000.0,
            "Value": 6_200_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 30, 10).astimezone())
        res_red1 = t_red1.update([{
            "Ticker": "SUPA",
            "Last Price": 420.0,
            "Daily Volume": 11_560_000.0,
            "Value": 8_300_000_000.0,
            "Avg Value 13D": 3_500_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 15, 31, 0).astimezone())
        self.assertEqual(res_red1["events"], [])

        # Lunch break (12:00-13:29) scans must NOT create 0-volume bars
        res_lunch = tracker.update([{
            "Ticker": "FPNI",
            "Last Price": 440.0,
            "Daily Volume": 4_579_300.0,
            "Value": 1_960_000_000.0,
            "Avg Value 13D": 280_000_000.0,
        }], now_dt=datetime(2026, 12, 2, 12, 30, 0).astimezone())
        self.assertEqual(res_lunch["dirty_bars"], [])
        self.assertEqual(res_lunch["events"], [])

        # Market open 09:00 bar must use Daily Open (not first scan's Last Price) so a red candle
        # bouncing off intraday low (Open 9575 -> Low 9500 -> Close 9525) does NOT fire as green!
        aadi_seed = [
            {
                "trade_date": "2026-12-04",
                "bar_slot": f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}",
                "ticker": "AADI",
                "bar_lot": 3300.0,
                "bar_value": 3_200_000_000.0,
                "open_price": 9900.0,
                "close_price": 9950.0,
            }
            for i in range(13)
        ]
        t_open = VolumeSurgeTracker(initial_bars=aadi_seed)
        t_open.update([{
            "Ticker": "AADI",
            "Daily Open": 9575.0,
            "Last Price": 9500.0,
            "Daily Volume": 1_000_000.0,
            "Value": 9_525_000_000.0,
        }], now_dt=datetime(2026, 12, 7, 9, 0, 10).astimezone())
        res_open_red = t_open.update([{
            "Ticker": "AADI",
            "Daily Open": 9575.0,
            "Last Price": 9525.0,
            "Daily Volume": 3_426_000.0,
            "Value": 32_600_000_000.0,
        }], now_dt=datetime(2026, 12, 7, 9, 1, 0).astimezone())
        self.assertEqual(res_open_red["events"], [])

    def test_summarize_rank_buckets_groups_top_10_20_30(self):
        import pandas as pd
        from services.dashboard_data import summarize_rank_buckets

        df = pd.DataFrame([
            {"Ticker": "BBCA", "Rank IHSG": 3, "Return (%)": 4.0, "Outcome": "WIN"},
            {"Ticker": "BBRI", "Rank IHSG": 10, "Return (%)": 2.0, "Outcome": "WIN"},
            {"Ticker": "ENRG", "Rank IHSG": 15, "Return (%)": -3.0, "Outcome": "LOSS"},
            {"Ticker": "PRDL", "Rank IHSG": 45, "Return (%)": 1.5, "Outcome": "WIN"},
        ])
        summary = summarize_rank_buckets(df)
        by_label = summary.set_index("Top Value IHSG").to_dict("index")
        self.assertEqual(by_label["Top 1 - 10"]["Total"], 2)
        self.assertEqual(by_label["Top 1 - 10"]["Total Return (%)"], 6.0)
        self.assertEqual(by_label["Top 11 - 20"]["Total Return (%)"], -3.0)
        self.assertEqual(by_label["Top 21 - 30"]["Total"], 0)
        self.assertEqual(by_label["Rank > 30"]["Total Return (%)"], 1.5)

    def test_market_cap_filter_blocks_below_1_trillion_in_screening_service(self):
        from unittest.mock import patch
        from services.market_cap_filter import MarketCapFilter
        from services.screening_service import ScreeningService

        fake_yahoo = {
            "BIGC": (2_000_000_000.0, 2_000_000_000_000.0),   # 2T -> pass
            "SMAL": (500_000_000.0, 400_000_000_000.0),       # 0.4T -> block
            "NONE": (None, None),                              # missing -> fail-open
        }
        calls = {"count": 0}

        def fetcher(ticker):
            calls["count"] += 1
            return fake_yahoo.get(ticker, (None, None))

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_market.db"
            mcap_filter = MarketCapFilter(database_file=db_path, fetcher=fetcher)
            service = ScreeningService(market_cap_filter=mcap_filter)

            def make_row(ticker, price=1000.0):
                return {
                    "Ticker": ticker,
                    "Last Price": price,
                    "Value": 5_000_000_000.0,
                    "Volatility ATR %": 5.0,
                    "STK(ATR)": 0.5,
                    "CMP(ATR)": 0.2,
                    "Composite %": 30.0,
                    "EXIT": 0,
                }

            rows = [make_row("BIGC"), make_row("SMAL"), make_row("NONE"), make_row("ACTV")]
            with patch.object(ScreeningService, "current_hhmmss", return_value=100000):
                # ACTV is already active -> must pass even if not in fake_yahoo or < 1T
                state_rows, _ = service.process(rows, active_tickers=["ACTV"])
                tickers_out = [r["Ticker"] for r in state_rows]

                self.assertIn("ACTV", tickers_out)
                self.assertIn("BIGC", tickers_out)
                self.assertIn("NONE", tickers_out)
                self.assertNotIn("SMAL", tickers_out)

                # Second scan must use in-memory cache without calling fetcher again for BIGC/SMAL
                prev_calls = calls["count"]
                service.process([make_row("BIGC"), make_row("SMAL")], active_tickers=[])
                self.assertEqual(calls["count"], prev_calls)

            # New instance reading from SQLite DB must also skip fetcher for BIGC/SMAL
            mcap_filter2 = MarketCapFilter(database_file=db_path, fetcher=fetcher)
            self.assertTrue(mcap_filter2.passes("BIGC", last_price=1000.0))
            self.assertFalse(mcap_filter2.passes("SMAL", last_price=800.0))
            self.assertEqual(calls["count"], prev_calls)

    def test_watchlist_entry_conditions_rules(self):
        from services.screening_service import ScreeningService

        base = {
            "Ticker": "TEST",
            "Last Price": 1050.0,
            "DEBUG Daily Low": 995.0,
            "MA8 Daily": 1000.0,
            "MA13 Daily": 980.0,
            "Prev High": 1040.0,
            "Prev Low": 990.0,
            "VMA13 Prev": 1_000_000.0,
            "Daily Volume": 5_000_000.0,
            "Avg Value 13D": 5_000_000_000.0,  # < 10B -> mult 5x, target 5m = (5B/20)*5 = 1.25B
            "_max_5m_value_today": 1_250_000_000.0,
            "IHSG New Low?": 0,
            "Volatility ATR %": 5.0,
            "Today %": 2.0,
            "STK(ATR)": 0.5,
            "CMP(ATR)": 0.2,
        }
        self.assertTrue(ScreeningService.entry_conditions(base))
        self.assertTrue(ScreeningService.watchlist_entry_conditions(base))

        # 0. ATR 4% - <5% requires Today % >= 3.0%
        atr45_fail = {**base, "Volatility ATR %": 4.5, "Today %": 2.9}
        atr45_ok = {**base, "Volatility ATR %": 4.5, "Today %": 3.0}
        self.assertFalse(ScreeningService.entry_conditions(atr45_fail))
        self.assertTrue(ScreeningService.entry_conditions(atr45_ok))

        # 1. IHSG New Low -> must break Prev High (Last Price > Prev High)
        ihsg_nl_fail = {**base, "IHSG New Low?": 1, "Last Price": 1040.0}
        self.assertFalse(ScreeningService.watchlist_entry_conditions(ihsg_nl_fail))
        ihsg_nl_ok = {**base, "IHSG New Low?": 1, "Last Price": 1045.0}
        self.assertTrue(ScreeningService.watchlist_entry_conditions(ihsg_nl_ok))

        # 2. Price must be above BOTH MA8 and MA13
        below_ma8 = {**base, "Last Price": 1000.0}
        self.assertFalse(ScreeningService.watchlist_entry_conditions(below_ma8))
        below_ma13 = {**base, "MA8 Daily": 950.0, "MA13 Daily": 1060.0}
        self.assertFalse(ScreeningService.watchlist_entry_conditions(below_ma13))

        # 3. Last Price must be > Prev Low (even if intraday Low dipped below Prev Low earlier!)
        dipped_but_recovered = {**base, "DEBUG Daily Low": 980.0, "Last Price": 1050.0, "Prev Low": 990.0}
        self.assertTrue(ScreeningService.watchlist_entry_conditions(dipped_but_recovered))
        still_below_prev_low = {**base, "Last Price": 990.0, "Prev Low": 990.0, "MA8 Daily": 950.0, "MA13 Daily": 940.0}
        self.assertFalse(ScreeningService.watchlist_entry_conditions(still_below_prev_low))

        # 4. 5-minute Value >= (Avg13D / 20) * mult AND 5-minute Volume >= mult * 5m prev_ma13_lot
        from services.volume_surge_tracker import VolumeSurgeTracker

        self.assertFalse(ScreeningService.watchlist_entry_conditions({**base, "_watchlist_5m_surge_ok": False}))
        self.assertTrue(ScreeningService.watchlist_entry_conditions({**base, "_watchlist_5m_surge_ok": True}))

        # Test VolumeSurgeTracker.metrics["watchlist_5m_surge_ok"] across all 3 tiers
        seed_5m = [
            {
                "trade_date": "2026-12-07",
                "bar_slot": f"{14 + (i * 5) // 60:02d}:{(i * 5) % 60:02d}",
                "ticker": "WL5M",
                "bar_lot": 1000.0,
                "bar_value": 200_000_000.0,
                "open_price": 1000.0,
                "close_price": 1005.0,
            }
            for i in range(13)
        ]

        # Tier 2 (Avg13D = 20B -> mult = 2.5x, target 5m val = (20B/20)*2.5 = 2.5B, target 5m lot = 2.5*1000 = 2500)
        t_wl = VolumeSurgeTracker(initial_bars=seed_5m)
        t_wl.update([{
            "Ticker": "WL5M",
            "Last Price": 1000.0,
            "Daily Volume": 1_000_000.0,
            "Value": 1_000_000_000.0,
            "Avg Value 13D": 20_000_000_000.0,
        }], now_dt=datetime(2026, 12, 8, 9, 10, 5).astimezone())
        # Enough 5m value (2.6B >= 2.5B) but 5m lot only 2000 (< 2500) -> False
        r_vol_fail = t_wl.update([{
            "Ticker": "WL5M",
            "Last Price": 1010.0,
            "Daily Volume": 1_200_000.0,
            "Value": 3_600_000_000.0,
            "Avg Value 13D": 20_000_000_000.0,
        }], now_dt=datetime(2026, 12, 8, 9, 12, 0).astimezone())
        self.assertFalse(r_vol_fail["metrics"]["WL5M"]["watchlist_5m_surge_ok"])

        # Now 5m lot = 2600 (>= 2500) AND 5m val = 2.6B (>= 2.5B) -> True!
        r_ok = t_wl.update([{
            "Ticker": "WL5M",
            "Last Price": 1020.0,
            "Daily Volume": 1_260_000.0,
            "Value": 3_600_000_000.0,
            "Avg Value 13D": 20_000_000_000.0,
        }], now_dt=datetime(2026, 12, 8, 9, 13, 0).astimezone())
        self.assertTrue(r_ok["metrics"]["WL5M"]["watchlist_5m_surge_ok"])

        # Even on a later 5m bar with low volume, watchlist_5m_surge_ok stays True for the rest of the day
        r_later = t_wl.update([{
            "Ticker": "WL5M",
            "Last Price": 1025.0,
            "Daily Volume": 1_270_000.0,
            "Value": 3_610_000_000.0,
            "Avg Value 13D": 20_000_000_000.0,
        }], now_dt=datetime(2026, 12, 8, 9, 20, 0).astimezone())
        self.assertTrue(r_later["metrics"]["WL5M"]["watchlist_5m_surge_ok"])

    def test_buy_list_new_optimizations_and_improved_trailing(self):
        from services.haka_haki_tracker import HakaHakiTracker

        engine = BuyListEngine()
        base_row = {
            "Ticker": "BUMI",
            "Last Price": "204",
            "Avg Price": "202",
            "Prev High": "200",
            "DEBUG Daily High": "208",
            "DEBUG Daily Low": "196",
            "EXIT": "0",
        }

        # 1. First 30 minutes (09:00-09:29:59): NO new BUY entries
        res_early = engine.update(
            [base_row],
            {"BUMI": base_row},
            now_dt=datetime(2026, 12, 9, 9, 15, 0).astimezone(),
        )
        self.assertEqual(res_early["new_buys"], [])

        # 2. Must Break H-1 (Last Price > Prev High)
        not_break = dict(base_row, **{"Last Price": "200", "Prev High": "200"})
        res_no_brk = engine.update(
            [not_break],
            {"BUMI": not_break},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
        )
        self.assertEqual(res_no_brk["new_buys"], [])

        # 3. Same-day Watchlist RE-ENTRY is blocked
        reentry_row = dict(base_row, _event="RE-ENTRY")
        res_re = engine.update(
            [reentry_row],
            {"BUMI": reentry_row},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
            reentry_tickers={"BUMI"},
        )
        self.assertEqual(res_re["new_buys"], [])

        # 4. HAKI > 2x blocks BUY (2x allowed, 3x blocked)
        res_haki_2 = engine.update(
            [base_row],
            {"BUMI": base_row},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
            haki_counts={"BUMI": 2},
        )
        self.assertEqual(len(res_haki_2["new_buys"]), 1)

        engine_h3 = BuyListEngine()
        res_haki_3 = engine_h3.update(
            [base_row],
            {"BUMI": base_row},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
            haki_counts={"BUMI": 3},
        )
        self.assertEqual(res_haki_3["new_buys"], [])

        # HakaHakiTracker counts distinct cooldown-gated HAKI_SPIKE alerts
        tracker = HakaHakiTracker(
            min_val_15m_pct=5.0,
            min_delta_value_rp=2_000_000_000.0,
            min_vol_surge_ratio=1.0,
            cooldown_seconds=300,
        )
        t0 = datetime(2026, 12, 9, 9, 30, 0).astimezone()
        for k in range(3):
            dt_base = t0 + timedelta(minutes=k * 12)
            v_base = 1_000_000_000.0 + k * 5_000_000_000.0
            tracker.update([{"Ticker": "HAKI", "Value": v_base, "Avg Value 13D": 10_000_000_000.0, "Haka/Haki %": 60.0, "Last Price": 500.0}], now_dt=dt_base)
            tracker.update([{"Ticker": "HAKI", "Value": v_base + 100_000_000.0, "Avg Value 13D": 10_000_000_000.0, "Haka/Haki %": 60.0, "Last Price": 500.0}], now_dt=dt_base + timedelta(minutes=1))
            tracker.update([{"Ticker": "HAKI", "Value": v_base + 3_100_000_000.0, "Avg Value 13D": 10_000_000_000.0, "Haka/Haki %": 20.0, "Last Price": 490.0}], now_dt=dt_base + timedelta(minutes=6))
        self.assertEqual(tracker.haki_counts.get("HAKI"), 3)

        # 5. Improved Exit: Breakeven lock at +2.5% and tight trailing at +3.5% (-1.5% from peak, min +1.5%)
        be_lvl = compute_sell_levels(1025, 1025, 980, buy_price=1000, highest_since_buy=1025)
        self.assertTrue(be_lvl["trailing_active"])
        self.assertEqual(be_lvl["trailing_price"], 1000.0)

        # Rally to +10% (1100 from 1000, day low 950) -> High - Range/2 = 1025,
        # but -1.5% from peak 1100 = 1083.5 -> floor 1080 (+8.0% locked!)
        tr_lvl = compute_sell_levels(1085, 1100, 950, buy_price=1000, highest_since_buy=1100)
        self.assertTrue(tr_lvl["trailing_active"])
        self.assertEqual(tr_lvl["trailing_price"], 1080.0)
        self.assertFalse(tr_lvl["is_trailing_sell"])
        tr_hit = compute_sell_levels(1080, 1100, 950, buy_price=1000, highest_since_buy=1100)
        self.assertTrue(tr_hit["is_trailing_sell"])

        # 6. Cap Today % <= 10.0% on Break H-1 BUY entry (prevent buying at the peak)
        row_over_10 = dict(base_row, **{"Today %": "10.5"})
        res_over_10 = BuyListEngine().update(
            [row_over_10],
            {"BUMI": row_over_10},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
        )
        self.assertEqual(res_over_10["new_buys"], [])

        row_at_10 = dict(base_row, **{"Today %": "10.0"})
        res_at_10 = BuyListEngine().update(
            [row_at_10],
            {"BUMI": row_at_10},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
        )
        self.assertEqual(len(res_at_10["new_buys"]), 1)

        row_prev_close_over_10 = dict(base_row, **{"Prev Close": "180"})  # (204/180 - 1)*100 = +13.33%
        res_pc_over_10 = BuyListEngine().update(
            [row_prev_close_over_10],
            {"BUMI": row_prev_close_over_10},
            now_dt=datetime(2026, 12, 9, 9, 35, 0).astimezone(),
        )
        self.assertEqual(res_pc_over_10["new_buys"], [])


if __name__ == "__main__":
    unittest.main()
