import time
import re

from datetime import datetime, time as dtime


from config import (
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    RESET_HOUR,
    RESET_MINUTE,
)


from integrations.telegram.alert import (
    TelegramAlert
)


from integrations.amibroker.controller import (
    AmibrokerController
)


from core.state_engine import (
    StateEngine
)
from core.buy_list_engine import (
    BuyListEngine
)


from core.database import (
    initialize_database,
    save_events,
    save_scalping_state,
    load_scalping_state,
    clear_scalping_state,
    save_buy_list_state,
    load_buy_list_state,
    load_buy_list_blocked_tickers,
    clear_buy_list_state,
    save_buy_sell_events,
    save_haka_haki_events,
    load_today_haki_counts,
    save_intraday_5m_bars,
    load_recent_5m_bars,
    prune_intraday_5m_bars,
    close_session_buy_sell_episodes,
    purge_daily_scan_data,
    get_screener_history_summary,
    export_screener_history_csv,
    save_scan_snapshot,
    sample_due_performance,
    close_session_episodes,
    get_daily_statistics_summary,
    purge_old_scan_data,
)

from services.screening_service import MAX_TODAY_PERCENT, ScreeningService
from services.haka_haki_tracker import HakaHakiTracker
from services.volume_surge_tracker import VolumeSurgeTracker
from services.scalping_rules import (
    IntradayGlitchGuard,
    compute_avg_price,
    compute_bow_buy_levels,
    compute_cmp_atr_ratio,
    compute_sell_levels,
    compute_stk_atr_ratio,
)

# ============================================================
# SETTINGS
# ============================================================

SCAN_INTERVAL_SECONDS = 12


# ============================================================
# VALUE
# ============================================================

def get_value(
    row
):

    try:

        value = row.get(
            "Value",
            row.get(
                "Value (Bio)",
                0
            )
        )

        return float(
            str(value)
            .replace(
                ",",
                ""
            )
            .strip()
        )

    except Exception:

        return 0.0

# ============================================================
# FORMAT VALUE
# ============================================================

def format_value(
    row
):

    value = get_value(
        row
    )
    value_bio = value / 1_000_000_000
    
    return (
        f"Rp {value_bio:,.2f} Bio"
    )


# ============================================================
# NUMBER
# ============================================================

def get_number(
    row,
    column,
    default=0.0
):

    try:

        value = str(
            row.get(
                column,
                default
            )
        ).strip()

        if value == "":
            return default

        return float(
            value.replace(
                ",",
                ""
            )
        )

    except Exception:

        return default

# ============================================================
# PRICE
# ============================================================

def get_price(
    row
):

    # --------------------------------------------------------
    # PRIORITAS 1: Last Price
    # --------------------------------------------------------

    try:

        value = row.get(
            "Last Price",
            ""
        )

        if value is not None:

            text = str(
                value
            ).strip()

            if text != "":

                return float(
                    text
                    .replace(",", "")
                )

    except Exception:

        pass

    # --------------------------------------------------------
    # PRIORITAS 2: Close
    # --------------------------------------------------------

    try:

        value = row.get(
            "Close",
            ""
        )

        if value is not None:

            text = str(
                value
            ).strip()

            if text != "":

                return float(
                    text
                    .replace(",", "")
                )

    except Exception:

        pass

    return 0.0

# ============================================================
# DATE PARSER
# ============================================================
#
# AmiBroker bisa mengeluarkan Date/Time dalam beberapa bentuk.
#
# Contoh:
#
# 29/09/2026
# 29/09/2026 14:00
# 29/09/2026 14:00:00
# 29/09/2026 14:00:00.000
# 2026-09-29
# 2026-09-29 14:00:00
#
# Kita hanya membutuhkan DATE-nya.
#
# ============================================================

def parse_ami_date(
    value
):

    if value is None:

        return None


    text = str(
        value
    ).strip()


    if not text:

        return None


    # --------------------------------------------------------
    # REMOVE QUOTES
    # --------------------------------------------------------

    text = text.strip(
        "\"'"
    )


    # --------------------------------------------------------
    # NORMALIZE SPACES
    # --------------------------------------------------------

    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()


    # --------------------------------------------------------
    # DIRECT DATETIME FORMATS
    # --------------------------------------------------------

    formats = [

        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",

        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",

        "%d/%m/%Y",
        "%Y-%m-%d",

    ]


    for fmt in formats:

        try:

            return datetime.strptime(
                text,
                fmt
            ).date()

        except ValueError:

            continue


    # --------------------------------------------------------
    # REMOVE MILLISECONDS
    # --------------------------------------------------------

    if "." in text:

        parts = text.split(
            ".",
            1
        )

        base = parts[0].strip()

        for fmt in formats:

            try:

                return datetime.strptime(
                    base,
                    fmt
                ).date()

            except ValueError:

                continue


    # --------------------------------------------------------
    # REGEX DD/MM/YYYY
    # --------------------------------------------------------
    #
    # Ini fallback penting.
    #
    # Kalau AmiBroker menghasilkan:
    #
    # 29/09/2026 14:00:00.xxx
    #
    # atau ada format tambahan lainnya,
    # kita tetap ambil tanggalnya.
    #
    # --------------------------------------------------------

    match = re.search(
        r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b",
        text
    )


    if match:

        try:

            day = int(
                match.group(1)
            )

            month = int(
                match.group(2)
            )

            year = int(
                match.group(3)
            )

            return datetime(
                year,
                month,
                day
            ).date()

        except ValueError:

            pass


    # --------------------------------------------------------
    # REGEX YYYY-MM-DD
    # --------------------------------------------------------

    match = re.search(
        r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b",
        text
    )


    if match:

        try:

            year = int(
                match.group(1)
            )

            month = int(
                match.group(2)
            )

            day = int(
                match.group(3)
            )

            return datetime(
                year,
                month,
                day
            ).date()

        except ValueError:

            pass


    # --------------------------------------------------------
    # UNKNOWN
    # --------------------------------------------------------

    return None


# ============================================================
# FILTER TODAY
# ============================================================

def filter_today(
    rows
):

    today = (
        datetime.now()
        .astimezone()
        .date()
    )


    today_rows = []


    for row in rows:

        raw_date = row.get(
            "Date/Time",
            ""
        )


        bar_date = parse_ami_date(
            raw_date
        )

        # ----------------------------------------------------
        # DEBUG
        # ----------------------------------------------------
        #
        # Kalau tanggal tidak terbaca, tampilkan agar mudah
        # mengetahui format asli dari AmiBroker.
        #
        # ----------------------------------------------------

        if bar_date is None:

            print(
                "DATE PARSE FAILED:",
                repr(raw_date)
            )

            continue


        # ----------------------------------------------------
        # FINAL TODAY FILTER
        # ----------------------------------------------------

        if bar_date != today:

            continue


        # ----------------------------------------------------
        # INTERNAL DATE
        # ----------------------------------------------------

        row["_bar_date"] = (
            bar_date
        )


        today_rows.append(
            row
        )


    return today_rows


def filter_max_today(rows, active_tickers=()):
    active = {
        str(ticker).strip().upper()
        for ticker in active_tickers
    }

    return [
        row
        for row in rows
        if (
            str(row.get("Ticker", "")).strip().upper() in active
            or get_number(row, "Today %", 0.0) <= MAX_TODAY_PERCENT
            # Keep restricted-market high alerts even when entry gain is capped.
            or (
                get_number(row, "Composite %", 0.0) > 75
                and get_number(row, "ALERT Close=High", 0.0) == 1
            )
        )
    ]


# ============================================================
# TIME + VALUE FILTER
# ============================================================

def filter_time_value(rows):

    now = datetime.now().astimezone()

    current_time = (
        now.hour * 10000
        + now.minute * 100
        + now.second
    )

    filtered_rows = []

    for row in rows:

        # ----------------------------------------------------
        # EXIT SELALU DITERUSKAN
        # ----------------------------------------------------

        try:
            exit_flag = float(
                str(
                    row.get(
                        "EXIT",
                        0
                    )
                ).replace(",", "")
            )
        except Exception:
            exit_flag = 0

        if exit_flag == 1:

            filtered_rows.append(
                row
            )

            continue

        # ----------------------------------------------------
        # VALUE
        # ----------------------------------------------------

        try:
            value = float(
                str(
                    row.get(
                        "Value",
                        0
                    )
                ).replace(",", "")
            )
        except Exception:
            value = 0

        # ----------------------------------------------------
        # SESI 1
        # 09:00 - 12:00
        # Value > 3 Bio
        # ----------------------------------------------------

        if (
            current_time >= 90000
            and current_time <= 120000
        ):

            if value > 3_000_000_000:

                filtered_rows.append(
                    row
                )

        # ----------------------------------------------------
        # SESI 2
        # 13:00 - 16:15
        # Value > 10 Bio
        # ----------------------------------------------------

        elif (
            current_time >= 130000
            and current_time <= 161500
        ):

            if value > 10_000_000_000:

                filtered_rows.append(
                    row
                )

    return filtered_rows



# ============================================================
# PRINT CURRENT
# ============================================================

def print_current(
    rows
):

    rows = sorted(
        rows,
        key=get_value,
        reverse=True
    )


    print()

    print(
        "=" * 110
    )


    print(
        f"CURRENT SCREEN : "
        f"{len(rows)} stocks"
    )


    print(
        "=" * 110
    )


    for index, row in enumerate(
        rows,
        start=1
    ):

        ticker = row.get(
            "Ticker",
            ""
        )


        close = row.get(
            "Last Price",
            row.get(
                "Close",
                ""
            )
        )


        value = format_value(
            row
        )

        avg_price = compute_avg_price(row) or 0.0

        daily_gain = get_number(
            row,
            "Today %",
            0
        )


        print(
            f"{index:>3}. "
            f"{ticker:<6} "
            f"Close={close:<10} "
            f"Avg={avg_price:,.2f} "
            f"Gain={daily_gain:+7.2f}% "
            f"Value={value}"
        )


# ============================================================
# PRINT EVENTS
# ============================================================

def print_events(
    events
):

    # ========================================================
    # NEW IN
    # ========================================================

    if events[
        "new_in"
    ]:

        print()

        print(
            ">>> NEW IN"
        )


        for row in events[
            "new_in"
        ]:

            ticker = row.get(
                "Ticker",
                ""
            )


            rank = row.get(
                "_rank",
                "-"
            )


            daily_gain = get_number(
                row,
                "Today %",
                0
            )



            print(
                f"    NEW IN    "
                f"{ticker:<6} "
                f"Rank=#{rank:<3} "
                f"Gain={daily_gain:+.2f}% "
                f"Value={format_value(row)}"
            )


    # ========================================================
    # RE-ENTRY
    # ========================================================

    if events[
        "re_entry"
    ]:

        print()

        print(
            ">>> RE-ENTRY"
        )


        for row in events[
            "re_entry"
        ]:

            ticker = row.get(
                "Ticker",
                ""
            )


            rank = row.get(
                "_rank",
                "-"
            )


            daily_gain = get_number(
                row,
                "Daily Gain %",
                0
            )


            print(
                f"    RE-ENTRY  "
                f"{ticker:<6} "
                f"Rank=#{rank:<3} "
                f"Gain={daily_gain:+.2f}% "
                f"Value={format_value(row)}"
            )


    # ========================================================
    # OUT
    # ========================================================

    if events[
        "out"
    ]:

        print()

        print(
            ">>> OUT"
        )


        for row in events[
            "out"
        ]:

            ticker = row.get(
                "Ticker",
                ""
            )


            rank = row.get(
                "_rank",
                "-"
            )


            close = get_number(
                row,
                "Close",
                0
            )


            stock75 = get_number(
                row,
                "Stock 75%",
                0
            )


            exit_level = get_number(
                row,
                "Exit Level",
                stock75 * 0.99
            )


            print(
                f"    OUT       "
                f"{ticker:<6} "
                f"Close={close:.2f} "
                f"Exit={exit_level:.2f} "
                f"Value={format_value(row)} "
                f"Reason={row.get('_exit_reason', 'EXIT=1')}"
            )


# ============================================================
# MAIN
# ============================================================

def main():

    # ========================================================
    # DATABASE
    # ========================================================

    initialize_database()
    export_screener_history_csv()


    # ========================================================
    # TELEGRAM
    # ========================================================

    telegram = TelegramAlert(
        TELEGRAM_BOT_TOKEN,
        TELEGRAM_CHAT_ID
    )


    # ========================================================
    # CONTROLLER
    # ========================================================

    controller = (
        AmibrokerController()
    )


    # ========================================================
    # STATE
    # ========================================================

    
    # ========================================================
    # STATE ENGINE + RESTORE CACHE
    # ========================================================

    state = StateEngine()

    saved_previous_map, saved_seen_tickers, saved_reentered_tickers = (
        load_scalping_state()

    )

    state.previous_map = saved_previous_map
    state.seen_tickers = saved_seen_tickers
    state.reentered_tickers = saved_reentered_tickers

    buy_list = BuyListEngine(
        active_buys=load_buy_list_state(),
        blocked_tickers=load_buy_list_blocked_tickers(),
    )
    haka_tracker = HakaHakiTracker(
        initial_haki_counts=load_today_haki_counts(),
    )
    volume_surge_tracker = VolumeSurgeTracker(
        initial_bars=load_recent_5m_bars(days=2),
    )
    glitch_guard = IntradayGlitchGuard()
    glitch_guard.seed(state.previous_map.values())
    sesi2_cleanup_date = None

    print(
        f"Cache state    : Active tickers: {len(state.previous_map)} | "
        f"Buy list: {len(buy_list.active_buys)} | "
        f"Previously seen: {len(state.seen_tickers)}"
    )

    screening = ScreeningService()

    scan_number = 0


    # ========================================================
    # HEADER
    # ========================================================

    print()

    print(
        "=" * 100
    )


    print(
        "SCALPING MONITOR"
    )


    print(
        f"Scan interval : "
        f"{SCAN_INTERVAL_SECONDS} seconds"
    )


    print(
        "Database      : core/data/scalping.db"
    )

    total, closed, wins, average_return, open_count = get_screener_history_summary()
    win_rate = (wins or 0) / closed * 100 if closed else 0
    print(
        f"History       : core/data/screener_history.csv | "
        f"Closed {closed or 0} | Win rate {win_rate:.1f}% | "
        f"Avg return {average_return or 0:+.2f}% | Open {open_count or 0}"
    )


    print(
        f"Max today     : <= {MAX_TODAY_PERCENT:.0f}% untuk kandidat baru"
    )


    print(
        "Exit buffer   : 1% below Stock75"
    )


    print(
        "VWAP           : Daily Value / Daily Volume"
    )


    print(
        "=" * 100
    )


    try:

        # ====================================================
        # CONNECT ONCE
        # ====================================================

        controller.connect()

        reset_time = dtime(RESET_HOUR, RESET_MINUTE, 0)
        now_initial = datetime.now()
        last_reset_date = now_initial.date() if now_initial.time() >= reset_time else None


        # ====================================================
        # LOOP
        # ====================================================

        while True:

            now = datetime.now()
            current_date = now.date()

            # =================================================
            # RESET AFTER 16.15 PM COMPUTER TIME
            # =================================================
            if now.time() >= reset_time and last_reset_date != current_date:
                print()
                print("=" * 100)
                print(
                    f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] "
                    f"SCALPING FILTER RESET ({RESET_HOUR:02d}:{RESET_MINUTE:02d})"
                )
                print(
                    "Reset saved scalping filter (lewat 16.15 / ganti hari) untuk sesi fresh."
                )
                print("=" * 100)

                ended_episodes = close_session_episodes(state.previous_map, exit_time=now.astimezone())
                if ended_episodes:
                    print(f"Closed at session end (Filter): {ended_episodes} episodes")
                ended_buys = close_session_buy_sell_episodes(buy_list.active_buys, exit_time=now.astimezone())
                if ended_buys:
                    print(f"Closed at session end (Buy-Sell): {ended_buys} positions")

                # -------------------------------------------------
                # 1. HASIL STATISTIK SESI SORE
                # -------------------------------------------------
                target_date_str = current_date.strftime("%Y-%m-%d")
                stats_summary = get_daily_statistics_summary(target_date=target_date_str)
                print()
                print(stats_summary["console_report"])
                print()

                # Kirim ringkasan statistik sore ke Telegram
                try:
                    telegram.send_message(stats_summary["telegram_text"])
                    print("Telegram      : Ringkasan statistik sore berhasil dikirim.")
                except Exception as tg_err:
                    print(f"Telegram Err  : Gagal mengirim statistik sore: {tg_err}")

                # -------------------------------------------------
                # 2. PEMBERSIHAN DATA SCAN HARIAN SETELAH STATISTIK
                # -------------------------------------------------
                print()
                print("[DAILY CLEANUP] Membersihkan data scan harian setelah statistik direkap...")
                try:
                    purge_res = purge_daily_scan_data(target_date=target_date_str, run_vacuum=True)
                    if purge_res["status"] == "SUCCESS":
                        dates_str = ", ".join(purge_res["purged_dates"])
                        print(
                            f"[DAILY CLEANUP] Selesai: {purge_res['observations_deleted']:,} baris observasi "
                            f"dan {purge_res['runs_deleted']:,} scan runs dihapus (Tanggal: {dates_str})."
                        )
                        print(
                            f"[DAILY CLEANUP] Ukuran DB: {purge_res['initial_size_mb']:.1f} MB -> "
                            f"{purge_res['final_size_mb']:.1f} MB (Hemat: {purge_res['freed_mb']:.1f} MB)."
                        )
                    else:
                        print(f"[DAILY CLEANUP] {purge_res.get('message', 'Tidak ada data scan harian yang perlu dibersihkan.')}")
                except Exception as purge_err:
                    print(f"[DAILY CLEANUP ERROR] Gagal membersihkan data scan harian: {purge_err}")

                state.reset()
                buy_list.reset()
                haka_tracker.reset()
                volume_surge_tracker.reset_day()
                prune_intraday_5m_bars(keep_days=2)
                glitch_guard.reset()
                sesi2_cleanup_date = None
                clear_scalping_state()
                clear_buy_list_state()
                telegram.reset()
                last_reset_date = current_date

            scan_start = (
                time.time()
            )


            scan_number += 1


            print()

            print(
                "-" * 100
            )


            print(
                f"SCAN #{scan_number}"
            )


            print(
                "-" * 100
            )


            # =================================================
            # AMIBROKER
            # =================================================

            rows = (
                controller.scan()
            )
            scan_observed_at = datetime.now().astimezone()
            # =================================================
            # FINAL TODAY FILTER
            # =================================================

            today_rows = filter_today(
                rows
            )

            today_rows, glitched_rows = glitch_guard.sanitize(
                today_rows,
                trade_date=now.date(),
            )
            if glitched_rows:
                for g_ticker, g_reason in glitched_rows:
                    print(f"[GLITCH GUARD] {g_ticker}: {g_reason} -> pakai snapshot terakhir")

            ranked_today = sorted(
                [r for r in today_rows if str(r.get("Ticker", "")).strip()],
                key=get_value,
                reverse=True,
            )
            ihsg_value_rank_by_ticker = {
                str(r.get("Ticker", "")).strip().upper(): idx
                for idx, r in enumerate(ranked_today, start=1)
            }
            for r_today in today_rows:
                t_k = str(r_today.get("Ticker", "")).strip().upper()
                if t_k:
                    r_today["_market_value_rank"] = ihsg_value_rank_by_ticker.get(t_k)

            scalping_rows = today_rows

            haka_result = haka_tracker.update(
                today_rows,
                watchlist_tickers=None,
                active_buys=buy_list.active_buys,
                now_dt=scan_observed_at,
            )

            vol_surge_result = volume_surge_tracker.update(
                today_rows,
                now_dt=scan_observed_at,
            )
            vol_metrics_by_ticker = vol_surge_result.get("metrics", {})
            for r_today in today_rows:
                t_k = str(r_today.get("Ticker", "")).strip().upper()
                if t_k and t_k in vol_metrics_by_ticker:
                    r_today["_max_5m_value_today"] = vol_metrics_by_ticker[t_k].get("max_bar_value_today", 0.0)
                    r_today["_watchlist_5m_surge_ok"] = vol_metrics_by_ticker[t_k].get("watchlist_5m_surge_ok", False)

            filtered_rows, close_high_rows = screening.process(
                scalping_rows,
                active_tickers=state.previous_map.keys(),
            )


            print(
                f"Raw rows      : {len(rows)}"
            )


            print(
                f"Today rows    : {len(today_rows)}"
            )

            print(
                f"Max today rows: {len(scalping_rows)}"
            )

            print(
                f"Value filtered  : {len(filtered_rows)}"
            )

            print()
            print("TODAY ROWS DEBUG")

            for row in filtered_rows:

                close = get_price(row)

                print(
                    row.get("Ticker", ""),
                    "| Close =", f"{close:,.2f}",
                    "| Value =", format_value(row),
                    "| Stock75 =", row.get("Stock 75%", ""),
                    "| ALERT =", row.get("ALERT Close=High", "")
                )

            current_time = now

            current_hhmmss = (
                current_time.hour * 10000
                + current_time.minute * 100
                + current_time.second
            )
            if 90000 <= current_hhmmss <= 120000:
                print("Value rule      : > 3B ATAU (> 2.5B & > Avg13D) | Alert 2x Avg13D")
            elif 133000 <= current_hhmmss <= 161500:
                print("Value rule      : > 10B ATAU (> 6B & > Avg13D) | Alert 2x Avg13D")
            else:
                print("Value rule      : di luar sesi entry")


            # =================================================
            # STATE ENGINE
            # =================================================

            
            active_before = set(state.previous_map.keys())
            events = state.update(filtered_rows)

            today_rows_by_ticker = {
                str(r.get("Ticker", "")).strip().upper(): r
                for r in today_rows
                if str(r.get("Ticker", "")).strip()
            }

            # Jalankan pembersihan Sesi 2 HANYA SEKALI saat Sesi 2 dimulai (13:30+):
            # keluarkan saham sisa Sesi 1 yang belum memenuhi Value Sesi 2.
            # Setelah itu, saham yang masuk dikunci normal sampai EXIT=1 atau SL -3%.
            if 133000 <= current_hhmmss <= 161500 and sesi2_cleanup_date != current_date:
                sesi2_cleanup_date = current_date
                failed_s2 = []
                prev_snapshots = {}
                for t_act, prev_row in list(state.previous_map.items()):
                    check_row = today_rows_by_ticker.get(t_act, prev_row)
                    if not ScreeningService.passes_value_13d(check_row):
                        failed_s2.append(t_act)
                        prev_snapshots[t_act] = check_row.copy()

                if failed_s2:
                    s2_outs = state.force_exit_tickers(
                        failed_s2,
                        latest_rows_by_ticker=today_rows_by_ticker,
                        reason="SESI2_VALUE_FILTER",
                    )
                    events["out"].extend(s2_outs)
                    events["current"] = [
                        r for r in events["current"]
                        if str(r.get("Ticker", "")).strip().upper() not in set(failed_s2)
                    ]
                    for t_fail, snap in prev_snapshots.items():
                        if t_fail in buy_list.active_buys:
                            today_rows_by_ticker[t_fail] = {
                                **snap,
                                "Ticker": t_fail,
                                "_force_exit": True,
                                "_exit_reason": "SESI2_VALUE_FILTER",
                            }
            haki_sell_tickers = {
                t_key
                for t_key, m in haka_result["metrics"].items()
                if m.get("signal") == "HAKI_SPIKE"
            }
            buy_events = buy_list.update(
                events["current"],
                today_rows_by_ticker=today_rows_by_ticker,
                now_dt=scan_observed_at,
                haki_tickers=haki_sell_tickers,
                reentry_tickers=state.reentered_tickers,
                haki_counts=haka_result.get("haki_counts"),
            )
            if buy_events["stoploss_tickers"]:
                sl_outs = state.force_exit_tickers(
                    buy_events["stoploss_tickers"],
                    latest_rows_by_ticker=today_rows_by_ticker,
                    reason="STOPLOSS_3PCT",
                )
                events["out"].extend(sl_outs)
                events["current"] = [
                    r for r in events["current"]
                    if str(r.get("Ticker", "")).strip().upper() not in buy_events["stoploss_tickers"]
                ]

            enriched_by_ticker = {}
            for r in events["current"]:
                ticker_key = str(r.get("Ticker", "")).strip().upper()
                avg_p = compute_avg_price(r)
                last_p = get_price(r)
                high_p = get_number(r, "DEBUG Daily High", get_number(r, "High", 0))
                low_p = get_number(r, "DEBUG Daily Low", get_number(r, "Low", 0))
                bow_info = compute_bow_buy_levels(last_p, avg_p)
                buy_rec = buy_list.active_buys.get(ticker_key)
                sell_info = compute_sell_levels(
                    last_p, high_p, low_p,
                    buy_price=buy_rec.get("buy_price") if buy_rec else None,
                    avg_price=avg_p,
                    highest_since_buy=buy_rec.get("highest_since_buy") if buy_rec else None,
                )
                r["Avg Price"] = avg_p
                r["STK(ATR)"] = compute_stk_atr_ratio(r) or 0.0
                r["CMP(ATR)"] = compute_cmp_atr_ratio(r) or 0.0
                r["_buy_status"] = bow_info["buy_status"]
                r["_bow_range"] = bow_info["bow_range"]
                r["_warning_status"] = sell_info["warning_status"]
                if ticker_key and ticker_key in ihsg_value_rank_by_ticker:
                    r["_market_value_rank"] = ihsg_value_rank_by_ticker[ticker_key]
                if ticker_key:
                    enriched_by_ticker[ticker_key] = r
                    if ticker_key in state.previous_map:
                        state.previous_map[ticker_key].update({
                            "Avg Price": r["Avg Price"],
                            "STK(ATR)": r["STK(ATR)"],
                            "CMP(ATR)": r["CMP(ATR)"],
                            "_buy_status": r["_buy_status"],
                            "_bow_range": r["_bow_range"],
                            "_warning_status": r["_warning_status"],
                            "_market_value_rank": r.get("_market_value_rank"),
                        })

            for ev_list_key in ("new_in", "re_entry"):
                for ev_row in events.get(ev_list_key, []):
                    t_key = str(ev_row.get("Ticker", "")).strip().upper()
                    src = enriched_by_ticker.get(t_key)
                    if src:
                        ev_row["Avg Price"] = src["Avg Price"]
                        ev_row["STK(ATR)"] = src["STK(ATR)"]
                        ev_row["CMP(ATR)"] = src["CMP(ATR)"]
                        ev_row["_buy_status"] = src["_buy_status"]
                        ev_row["_bow_range"] = src["_bow_range"]
                        ev_row["_warning_status"] = src["_warning_status"]

            for r in events["current"]:
                t_key = str(r.get("Ticker", "")).strip().upper()
                m = haka_result["metrics"].get(t_key)
                if m:
                    r["_val_15m_pct"] = m["val_15m_pct"]
                    r["_delta_haka_15m"] = m["delta_haka"]
                    r["_haka_signal"] = m["signal"]
                    if t_key in state.previous_map:
                        state.previous_map[t_key].update({
                            "_val_15m_pct": m["val_15m_pct"],
                            "_delta_haka_15m": m["delta_haka"],
                            "_haka_signal": m["signal"],
                        })

            save_intraday_5m_bars(vol_surge_result["dirty_bars"])
            volume_surge_alerts = vol_surge_result["events"]

            # Simpan kondisi terbaru untuk pemulihan saat restart.
            save_scalping_state(
                state.previous_map,
                state.seen_tickers,
                state.reentered_tickers,
            )
            save_buy_list_state(
                buy_list.active_buys,
                blocked_tickers=buy_list.blocked_tickers,
            )

            

            # =================================================
            # CURRENT
            # =================================================

            print_current(
                events[
                    "current"
                ]
            )


            # =================================================
            # EVENTS
            # =================================================

            print_events(
                events
            )


            # =================================================
            # DATABASE
            # =================================================

            scan_id = save_scan_snapshot(
                rows,
                scan_time=scan_observed_at,
                today_tickers={row.get("Ticker", "") for row in today_rows},
                active_before=active_before,
                candidate_tickers={
                    row.get("Ticker", "") for row in filtered_rows
                    if str(row.get("Ticker", "")).strip().upper() not in active_before
                },
                events=events,
            )

            save_events(events, scan_id=scan_id)
            save_buy_sell_events(buy_events, scan_id=scan_id)
            save_haka_haki_events(haka_result["events"])
            sample_due_performance(today_rows, actual_time=scan_observed_at)

            if events["new_in"] or events["re_entry"] or events["out"]:
                total, closed, wins, average_return, open_count = get_screener_history_summary()
                win_rate = (wins or 0) / closed * 100 if closed else 0
                print(
                    f"HISTORY       : {closed or 0} closed episodes | "
                    f"Win rate {win_rate:.1f}% | "
                    f"Avg return {average_return or 0:+.2f}% | Open {open_count or 0}"
                )


            # =================================================
            # TELEGRAM
            # =================================================

            # =================================================
            # TELEGRAM
            # =================================================

            # -------------------------------------------------
            # CURRENT FILTER
            # -------------------------------------------------

            telegram.send_filter(
                events["current"],
                buy_list_rows=buy_list.active_buys,
            )

            # -------------------------------------------------
            # EXISTING EVENTS
            # -------------------------------------------------

            telegram.send_events(
                events
            )

            # -------------------------------------------------
            # CLOSE = HIGH ALERT
            # -------------------------------------------------

            telegram.send_close_high_alerts(
                close_high_rows
            )

            telegram.send_buy_sell_events(
                buy_events
            )

            telegram.send_haka_haki_events(
                haka_result["events"]
            )

            telegram.send_value_2x_alerts(
                volume_surge_alerts
            )


            # =================================================
            # TIMING
            # =================================================

            elapsed = (
                time.time()
                - scan_start
            )


            wait_time = max(
                0,
                SCAN_INTERVAL_SECONDS
                - elapsed
            )


            print()

            print(
                f"Scan time      : "
                f"{elapsed:.2f}s"
            )


            print(
                f"Next scan in   : "
                f"{wait_time:.2f}s"
            )


            time.sleep(
                wait_time
            )


    except KeyboardInterrupt:

        print()

        print(
            "Stopping scanner..."
        )


    except Exception as exc:

        print()

        print(
            "=" * 100
        )


        print(
            "SCANNER ERROR"
        )


        print(
            "=" * 100
        )


        print(
            repr(exc)
        )


    finally:

        controller.close()


        print(
            "Scanner stopped."
        )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()
