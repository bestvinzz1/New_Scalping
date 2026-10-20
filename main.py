import time
import re

from datetime import datetime


from config import (
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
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


from core.database import (
    initialize_database,
    save_events,
    save_scalping_state,
    load_scalping_state
)

from services.screening_service import ScreeningService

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
        # MORNING
        # 09:00 - 12:59
        # Value > 1 Bio
        # ----------------------------------------------------

        if (
            current_time >= 90000
            and current_time < 130000
        ):

            if value > 2_500_000_000:

                filtered_rows.append(
                    row
                )

        # ----------------------------------------------------
        # AFTERNOON
        # 13:00 - 16:00
        # Value > 5 Bio
        # ----------------------------------------------------

        elif (
            current_time >= 130000
            and current_time <= 160000
        ):

            if value > 5_000_000_000:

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


        daily_gain = get_number(
            row,
            "Today %",
            0
        )


        print(
            f"{index:>3}. "
            f"{ticker:<6} "
            f"Close={close:<10} "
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
                f"Value={format_value(row)}"
            )


# ============================================================
# MAIN
# ============================================================

def main():

    # ========================================================
    # DATABASE
    # ========================================================

    initialize_database()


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

    saved_previous_map, saved_seen_tickers = (
        load_scalping_state()
    )

    state.previous_map = saved_previous_map
    state.seen_tickers = saved_seen_tickers

    print(
        "Cache restored | "
        f"Active tickers: {len(state.previous_map)} | "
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
        "Database      : data/scalping.db"
    )


    print(
        "Today filter  : Python final filter"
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


        # ====================================================
        # LOOP
        # ====================================================

        while True:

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
            # =================================================
            # FINAL TODAY FILTER
            # =================================================

            today_rows = filter_today(
                rows
            )

            filtered_rows, close_high_rows = screening.process(
                today_rows,
                active_tickers=state.previous_map.keys()
            )


            print(
                f"Raw rows      : {len(rows)}"
            )


            print(
                f"Today rows    : {len(today_rows)}"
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

            current_time = datetime.now().astimezone()

            if (
                current_time.hour * 10000
                + current_time.minute * 100
                + current_time.second
            ) < 130000:

                print(
                    "Value rule      : > Rp1 Bio"
                )

            else:

                print(
                    "Value rule      : > Rp5 Bio"
                )


            # =================================================
            # STATE ENGINE
            # =================================================

            
            events = state.update(filtered_rows)

            # Simpan kondisi terbaru untuk pemulihan saat restart.
            save_scalping_state(
                state.previous_map,
                state.seen_tickers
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

            save_events(
                events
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
                events["current"]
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