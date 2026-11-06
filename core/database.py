import sqlite3
import csv
import json
import zlib
from pathlib import Path
from datetime import datetime, time


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_FILE = DATA_DIR / "scalping.db"
HISTORY_CSV_FILE = DATA_DIR / "screener_history.csv"


# ============================================================
# CONNECTION
# ============================================================

def get_connection(database_file=None):
    DATA_DIR.mkdir(exist_ok=True)

    connection = sqlite3.connect(database_file or DATABASE_FILE)

    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=5000")

    return connection


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

def initialize_database(database_file=None):

    connection = get_connection(database_file)
    cursor = connection.cursor()

    # --------------------------------------------------------
    # SIGNAL EVENTS
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS signal_events (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            event_time TEXT NOT NULL,

            ticker TEXT NOT NULL,

            event_type TEXT NOT NULL,

            price REAL,

            value_bio REAL,

            rank INTEGER,

            range_pct REAL,

            stock_75 REAL,

            atr14 REAL,

            atr14_pct REAL
        )
    """)

    # --------------------------------------------------------
    # SIGNAL PERFORMANCE
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS signal_performance (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            signal_id INTEGER NOT NULL,

            ticker TEXT NOT NULL,

            target_seconds INTEGER NOT NULL,

            target_time TEXT NOT NULL,

            actual_time TEXT,

            signal_price REAL,

            measured_price REAL,

            return_pct REAL,

            status TEXT NOT NULL,

            UNIQUE(signal_id, target_seconds),

            FOREIGN KEY(signal_id)
                REFERENCES signal_events(id)
        )
    """)

    # --------------------------------------------------------
    # INDEXES
    # --------------------------------------------------------

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_events_time
        ON signal_events(event_time)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_events_ticker
        ON signal_events(ticker)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_events_type
        ON signal_events(event_type)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_events_ticker_time
        ON signal_events(ticker, event_time)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_performance_signal
        ON signal_performance(signal_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_signal_performance_target
        ON signal_performance(target_seconds)
    """)

    
    # --------------------------------------------------------
    # SCALPING STATE CACHE
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scalping_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS paper_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            signal_time TEXT,
            entry_time TEXT NOT NULL,
            entry_price REAL NOT NULL,
            sl_price REAL NOT NULL,
            initial_sl_price REAL,
            tp_price REAL NOT NULL,
            lots INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('OPEN', 'TP', 'SL', 'CLOSED')),
            exit_time TEXT,
            exit_price REAL,
            pnl_rp REAL,
            pnl_pct REAL,
            reason TEXT,
            confidence REAL,
            signal_reason TEXT,
            entry_fee_pct REAL NOT NULL DEFAULT 0.15,
            exit_fee_pct REAL NOT NULL DEFAULT 0.25,
            risk_amount REAL,
            remaining_shares INTEGER,
            partial_taken INTEGER NOT NULL DEFAULT 0,
            partial_shares INTEGER NOT NULL DEFAULT 0,
            partial_exit_time TEXT,
            partial_exit_price REAL,
            partial_pnl_rp REAL,
            exit_reason TEXT,
            universe_code TEXT,
            daily_value REAL,
            ma8_daily REAL
        )
    """)
    ensure_paper_trade_schema(connection)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_paper_trades_status_ticker
        ON paper_trades(status, ticker)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_paper_trades_exit_time
        ON paper_trades(exit_time)
    """)

    # One row per continuous period a ticker stays on the screener.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS screener_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            entry_type TEXT NOT NULL,
            entry_time TEXT NOT NULL,
            entry_price REAL,
            entry_rank INTEGER,
            entry_value_bio REAL,
            exit_time TEXT,
            exit_price REAL,
            exit_reason TEXT,
            return_pct REAL,
            duration_seconds REAL,
            outcome TEXT,
            entry_scan_id INTEGER,
            exit_scan_id INTEGER,
            max_favorable_pct REAL,
            max_adverse_pct REAL
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_screener_history_ticker_entry
        ON screener_history(ticker, entry_time)
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS database_migrations (
            migration_key TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scan_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_time TEXT NOT NULL,
            trade_date TEXT,
            raw_row_count INTEGER NOT NULL DEFAULT 0,
            today_row_count INTEGER NOT NULL DEFAULT 0,
            candidate_count INTEGER NOT NULL DEFAULT 0,
            active_count INTEGER NOT NULL DEFAULT 0,
            entry_count INTEGER NOT NULL DEFAULT 0,
            reentry_count INTEGER NOT NULL DEFAULT 0,
            exit_count INTEGER NOT NULL DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scan_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_id INTEGER NOT NULL,
            ticker TEXT NOT NULL,
            bar_date TEXT,
            bar_time TEXT,
            last_price REAL,
            today_pct REAL,
            value REAL,
            range_pct REAL,
            stock_position_pct REAL,
            composite_pct REAL,
            stock_75 REAL,
            stock_90 REAL,
            stock_50 REAL,
            volatility_atr_pct REAL,
            haka_haki_pct REAL,
            exit_signal INTEGER NOT NULL DEFAULT 0,
            close_high INTEGER NOT NULL DEFAULT 0,
            is_today INTEGER NOT NULL DEFAULT 0,
            was_active INTEGER NOT NULL DEFAULT 0,
            entry_candidate INTEGER NOT NULL DEFAULT 0,
            current_after_scan INTEGER NOT NULL DEFAULT 0,
            screen_status TEXT NOT NULL,
            row_json BLOB NOT NULL,
            UNIQUE(scan_id, ticker),
            FOREIGN KEY(scan_id) REFERENCES scan_runs(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_runs_time ON scan_runs(scan_time)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_observations_run ON scan_observations(scan_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_observations_ticker ON scan_observations(ticker, scan_id)")

    _ensure_column(connection, "signal_events", "scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "entry_scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "exit_scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "max_favorable_pct", "REAL")
    _ensure_column(connection, "screener_history", "max_adverse_pct", "REAL")


    connection.commit()
    connection.close()

    backfill_screener_history_from_signal_events(database_file)


def _ensure_column(connection, table, column, column_type):
    existing = {
        row[1]
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in existing:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")


def ensure_paper_trade_schema(connection):
    """Apply additive paper-trade migrations to an existing connection."""
    for column, column_type in (
        ("initial_sl_price", "REAL"),
        ("remaining_shares", "INTEGER"),
        ("partial_taken", "INTEGER NOT NULL DEFAULT 0"),
        ("partial_shares", "INTEGER NOT NULL DEFAULT 0"),
        ("partial_exit_time", "TEXT"),
        ("partial_exit_price", "REAL"),
        ("partial_pnl_rp", "REAL"),
        ("exit_reason", "TEXT"),
        ("universe_code", "TEXT"),
        ("daily_value", "REAL"),
        ("ma8_daily", "REAL"),
    ):
        _ensure_column(connection, "paper_trades", column, column_type)

    connection.execute("""
        UPDATE paper_trades
        SET initial_sl_price=sl_price
        WHERE initial_sl_price IS NULL
    """)
    connection.execute("""
        UPDATE paper_trades
        SET remaining_shares=lots * 100
        WHERE status='OPEN' AND remaining_shares IS NULL
    """)


def save_scan_snapshot(
    rows,
    *,
    scan_time,
    today_tickers,
    active_before,
    candidate_tickers,
    events,
):
    """Persist the full AmiBroker export and this scan's screener decisions."""
    today_tickers = {str(item).upper() for item in today_tickers}
    active_before = {str(item).upper() for item in active_before}
    candidate_tickers = {str(item).upper() for item in candidate_tickers}
    active_after = {
        str(row.get("Ticker", "")).strip().upper()
        for row in events.get("current", [])
    }
    entered = {
        str(row.get("Ticker", "")).strip().upper()
        for row in events.get("new_in", []) + events.get("re_entry", [])
    }
    exited = {
        str(row.get("Ticker", "")).strip().upper()
        for row in events.get("out", [])
    }
    rows_by_ticker = {
        str(row.get("Ticker", "")).strip().upper(): row
        for row in rows
        if str(row.get("Ticker", "")).strip()
    }

    scan_iso = scan_time.isoformat(timespec="seconds")
    trade_date = scan_time.date().isoformat()
    connection = get_connection()
    try:
        cursor = connection.execute("""
            INSERT INTO scan_runs
            (scan_time, trade_date, raw_row_count, today_row_count,
             candidate_count, active_count, entry_count, reentry_count, exit_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            scan_iso, trade_date, len(rows), len(today_tickers), len(candidate_tickers),
            len(active_after), len(events.get("new_in", [])),
            len(events.get("re_entry", [])), len(events.get("out", [])),
        ))
        scan_id = cursor.lastrowid

        observations = []
        for row in rows:
            ticker = str(row.get("Ticker", "")).strip().upper()
            if not ticker:
                continue
            is_today = ticker in today_tickers
            was_active = ticker in active_before
            is_candidate = ticker in candidate_tickers
            is_current = ticker in active_after
            exit_signal = _number(row.get("EXIT")) == 1
            close_high = _number(row.get("ALERT Close=High")) == 1
            if ticker in exited:
                status = "OUT"
            elif ticker in entered:
                status = "ENTRY"
            elif is_current:
                status = "ACTIVE"
            elif is_candidate:
                status = "CANDIDATE"
            elif is_today:
                status = "FILTERED"
            else:
                status = "STALE"

            bar_date = row.get("_bar_date")
            observations.append((
                scan_id, ticker, str(bar_date) if bar_date else None,
                row.get("Date/Time"),
                next((value for value in (
                    _number(row.get("Last Price")), _number(row.get("Close"))
                ) if value is not None), None),
                _number(row.get("Today %")), _number(row.get("Value")),
                _number(row.get("Range %")), _number(row.get("Stock Position %")),
                _number(row.get("Composite %")), _number(row.get("Stock 75%")),
                _number(row.get("Stock 90%")), _number(row.get("Stock 50%")),
                _number(row.get("Volatility ATR %")), _number(row.get("Haka/Haki %")),
                int(exit_signal), int(close_high), int(is_today), int(was_active),
                int(is_candidate), int(is_current), status,
                zlib.compress(
                    json.dumps(row, ensure_ascii=False, default=str).encode("utf-8"),
                    level=6,
                ),
            ))

        connection.executemany("""
            INSERT OR REPLACE INTO scan_observations
            (scan_id, ticker, bar_date, bar_time, last_price, today_pct, value,
             range_pct, stock_position_pct, composite_pct, stock_75, stock_90,
             stock_50, volatility_atr_pct, haka_haki_pct, exit_signal,
             close_high, is_today, was_active, entry_candidate,
             current_after_scan, screen_status, row_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, observations)

        for ticker in active_after | exited:
            row = rows_by_ticker.get(ticker)
            if not row:
                continue
            price = next((value for value in (
                _number(row.get("Last Price")), _number(row.get("Close"))
            ) if value is not None and value > 0), None)
            if price is None:
                continue
            episode = connection.execute("""
                SELECT id, entry_price FROM screener_history
                WHERE ticker=? AND exit_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()
            if episode and episode[1] and episode[1] > 0:
                move_pct = ((price / episode[1]) - 1) * 100
                connection.execute("""
                    UPDATE screener_history
                    SET max_favorable_pct=MAX(COALESCE(max_favorable_pct, 0), ?),
                        max_adverse_pct=MIN(COALESCE(max_adverse_pct, 0), ?)
                    WHERE id=?
                """, (move_pct, move_pct, episode[0]))
        connection.commit()
        return scan_id
    finally:
        connection.close()


    
# ============================================================
# SAVE / LOAD SCALPING STATE
# ============================================================

def save_scalping_state(previous_map, seen_tickers):
    import json

    state_data = {
        "previous_map": previous_map,
        "seen_tickers": sorted(seen_tickers),
    }

    state_json = json.dumps(
        state_data,
        ensure_ascii=False,
        default=str
    )

    updated_at = datetime.now().isoformat(
        timespec="seconds"
    )

    connection = get_connection()

    try:
        connection.execute("""
            INSERT INTO scalping_state (
                id, state_json, updated_at
            )
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
        """, (state_json, updated_at))

        connection.commit()

    finally:
        connection.close()


def is_scalping_state_valid(updated_at_str, now_dt=None):
    if not updated_at_str:
        return False
    now = now_dt if now_dt is not None else datetime.now()
    try:
        updated_dt = datetime.fromisoformat(str(updated_at_str))
    except (ValueError, TypeError):
        return False
    if updated_dt.date() != now.date():
        return False
    if now.time() >= time(16, 15):
        return False
    return True

def _unused_old_valid(updated_at_str, now_dt=None):
    """
    Reset jika tanggal tersimpan bukan hari ini atau waktu komputer sudah lewat 16.15.
    """
    if not updated_at_str:
        return False

    now = now_dt if now_dt is not None else datetime.now()

    try:
        updated_dt = datetime.fromisoformat(str(updated_at_str))
    except (ValueError, TypeError):
        return False

    # Reset jika tanggal bukan hari ini (komputer)
    if updated_dt.date() != now.date():
        return False

    # Reset jika waktu komputer sudah lewat 16:15
    if now.time() >= time(16, 15):
        return False

    return True


def clear_scalping_state():
    """
    Menghapus cache scalping_state dari database.
    """
    connection = get_connection()
    try:
        connection.execute("DELETE FROM scalping_state WHERE id = 1")
        connection.commit()
    finally:
        connection.close()


def load_scalping_state(now_dt=None):
    import json

    connection = get_connection()

    try:
        row = connection.execute("""
            SELECT state_json, updated_at
            FROM scalping_state
            WHERE id = 1
        """).fetchone()

    finally:
        connection.close()

    if not row:
        return {}, set()

    try:
        state_json, updated_at = row

        if not is_scalping_state_valid(updated_at, now_dt=now_dt):
            print(
                f"INFO: Cache scalping dari {updated_at} telah di-reset (bukan hari ini atau waktu komputer sudah lewat 16.15)."
            )
            clear_scalping_state()
            return {}, set()

        state_data = json.loads(state_json)

        previous_map = state_data.get(
            "previous_map", {}
        )

        seen_tickers = set(
            state_data.get("seen_tickers", [])
        )

        return previous_map, seen_tickers

    except (json.JSONDecodeError, TypeError, AttributeError):
        clear_scalping_state()
        print(
            "WARNING: Cache Scalping State tidak dapat dibaca. "
            "State dimulai dari kosong."
        )
        return {}, set()



# ============================================================
# NUMBER PARSER
# ============================================================

def _number(value):

    try:

        if value is None:
            return None

        value = str(value).replace(",", "").strip()

        if value == "":
            return None

        return float(value)

    except Exception:

        return None


# ============================================================
# SAVE SINGLE EVENT
# ============================================================

def save_event(event_type, row, rank=None, scan_id=None):

    connection = get_connection()
    cursor = connection.cursor()

    event_time = (
        datetime.now()
        .astimezone()
        .isoformat(timespec="seconds")
    )

    ticker = str(
        row.get("Ticker", "")
    ).strip().upper()

    if not ticker:
        connection.close()
        return None

    price = next((value for value in (
        _number(row.get("_event_price")),
        _number(row.get("Last Price")),
        _number(row.get("Close")),
    ) if value is not None), None)

    value_bio = _number(row.get("Value (Bio)"))
    if value_bio is None:
        value = _number(row.get("Value"))
        value_bio = value / 1_000_000_000 if value is not None else None

    range_pct = _number(
        row.get("Range %")
    )

    stock_75 = _number(
        row.get("Stock 75%")
    )

    atr14 = _number(
        row.get("ATR14")
    )

    atr14_pct = _number(
        row.get("ATR14 %")
    )

    cursor.execute("""
        INSERT INTO signal_events (
            event_time,
            ticker,
            event_type,
            scan_id,
            price,
            value_bio,
            rank,
            range_pct,
            stock_75,
            atr14,
            atr14_pct
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        event_time,
        ticker,
        event_type,
        scan_id,
        price,
        value_bio,
        rank,
        range_pct,
        stock_75,
        atr14,
        atr14_pct
    ))

    signal_id = cursor.lastrowid

    connection.commit()
    connection.close()

    return signal_id


# ============================================================
# SAVE EVENTS
# ============================================================

def save_events(events, scan_id=None):

    saved_signals = []

    # --------------------------------------------------------
    # NEW IN
    # --------------------------------------------------------

    for event in events.get("new_in", []):

        signal_id = save_event(
            "NEW_IN",
            event,
            event.get("_rank"),
            scan_id,
        )

        if signal_id:

            entry_price = next((value for value in (
                _number(event.get("_event_price")),
                _number(event.get("Last Price")),
                _number(event.get("Close")),
            ) if value is not None), None)
            if entry_price and entry_price > 0:
                entry_time = event.get("_entry_time")
                try:
                    signal_time = datetime.fromisoformat(entry_time) if entry_time else datetime.now().astimezone()
                except ValueError:
                    signal_time = datetime.now().astimezone()
                create_performance_targets(
                    signal_id,
                    str(event.get("Ticker", "")).strip().upper(),
                    signal_time,
                    entry_price,
                )

            saved_signals.append({
                "signal_id": signal_id,
                "event_type": "NEW_IN",
                "row": event.copy()
            })

    # --------------------------------------------------------
    # RE-ENTRY
    # --------------------------------------------------------

    for event in events.get("re_entry", []):

        signal_id = save_event(
            "RE_ENTRY",
            event,
            event.get("_rank"),
            scan_id,
        )

        if signal_id:

            entry_price = next((value for value in (
                _number(event.get("_event_price")),
                _number(event.get("Last Price")),
                _number(event.get("Close")),
            ) if value is not None), None)
            if entry_price and entry_price > 0:
                entry_time = event.get("_entry_time")
                try:
                    signal_time = datetime.fromisoformat(entry_time) if entry_time else datetime.now().astimezone()
                except ValueError:
                    signal_time = datetime.now().astimezone()
                create_performance_targets(
                    signal_id,
                    str(event.get("Ticker", "")).strip().upper(),
                    signal_time,
                    entry_price,
                )

            saved_signals.append({
                "signal_id": signal_id,
                "event_type": "RE_ENTRY",
                "row": event.copy()
            })

    # --------------------------------------------------------
    # OUT
    # --------------------------------------------------------

    for event in events.get("out", []):

        save_event(
            "OUT",
            event,
            event.get("_rank"),
            scan_id,
        )

    # Save entry/exit episodes separately from the raw signal log.
    # This makes the screener history directly reviewable and measurable.
    connection = get_connection()
    try:
        for event_type in ("NEW_IN", "RE_ENTRY"):
            for event in events.get("new_in" if event_type == "NEW_IN" else "re_entry", []):
                ticker = str(event.get("Ticker", "")).strip().upper()
                if not ticker:
                    continue
                entry_time = event.get("_entry_time") or datetime.now().astimezone().isoformat(timespec="seconds")
                connection.execute("""
                    INSERT INTO screener_history
                    (ticker, entry_type, entry_time, entry_price, entry_rank,
                     entry_value_bio, entry_scan_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    ticker, event_type, entry_time,
                    _number(event.get("_event_price")) or _number(event.get("Last Price")) or _number(event.get("Close")),
                    _number(event.get("_rank")),
                    _number(event.get("Value")) / 1_000_000_000 if _number(event.get("Value")) is not None else _number(event.get("Value (Bio)")),
                    scan_id,
                ))

        for event in events.get("out", []):
            ticker = str(event.get("Ticker", "")).strip().upper()
            if not ticker:
                continue
            exit_time = datetime.now().astimezone().isoformat(timespec="seconds")
            exit_price = _number(event.get("_event_price")) or _number(event.get("Last Price")) or _number(event.get("Close"))
            open_episode = connection.execute("""
                SELECT id, entry_time, entry_price FROM screener_history
                WHERE ticker = ? AND exit_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()

            if open_episode:
                episode_id, entry_time, entry_price = open_episode
                return_pct = ((exit_price / entry_price) - 1) * 100 if entry_price and exit_price else None
                try:
                    duration = (datetime.fromisoformat(exit_time) - datetime.fromisoformat(entry_time)).total_seconds()
                except (ValueError, TypeError):
                    duration = None
                outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
                connection.execute("""
                    UPDATE screener_history SET exit_time=?, exit_price=?, exit_reason=?,
                    return_pct=?, duration_seconds=?, outcome=?, exit_scan_id=? WHERE id=?
                """, (exit_time, exit_price, event.get("_exit_reason", "EXIT=1"), return_pct, duration, outcome, scan_id, episode_id))
            else:
                # Entry may predate this history feature; retain the OUT for visibility.
                entry_time = event.get("_entry_time") or exit_time
                entry_price = _number(event.get("_entry_price"))
                return_pct = ((exit_price / entry_price) - 1) * 100 if entry_price and exit_price else None
                try:
                    duration = (datetime.fromisoformat(exit_time) - datetime.fromisoformat(entry_time)).total_seconds()
                except (ValueError, TypeError):
                    duration = None
                outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
                connection.execute("""
                    INSERT INTO screener_history
                    (ticker, entry_type, entry_time, entry_price, entry_rank, entry_value_bio,
                     exit_time, exit_price, exit_reason, return_pct, duration_seconds, outcome,
                     exit_scan_id)
                    VALUES (?, 'LEGACY', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (ticker, entry_time, entry_price, _number(event.get("_rank")), None,
                      exit_time, exit_price, event.get("_exit_reason", "EXIT=1"), return_pct, duration, outcome, scan_id))

        connection.commit()
    finally:
        connection.close()

    if events.get("new_in") or events.get("re_entry") or events.get("out"):
        export_screener_history_csv()

    return saved_signals


def export_screener_history_csv():
    """Refresh a spreadsheet-friendly copy of the screener episodes."""
    connection = get_connection()
    try:
        rows = connection.execute("""
            SELECT ticker, entry_type, entry_time, entry_price, entry_rank,
                   entry_value_bio, exit_time, exit_price, exit_reason,
                   return_pct, duration_seconds, outcome, max_favorable_pct,
                   max_adverse_pct, entry_scan_id, exit_scan_id
            FROM screener_history ORDER BY entry_time, id
        """).fetchall()
    finally:
        connection.close()

    columns = ["ticker", "entry_type", "entry_time", "entry_price", "entry_rank",
               "entry_value_bio", "exit_time", "exit_price", "exit_reason",
               "return_pct", "duration_seconds", "outcome", "max_favorable_pct",
               "max_adverse_pct", "entry_scan_id", "exit_scan_id"]
    with HISTORY_CSV_FILE.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(columns)
        writer.writerows(rows)


def get_screener_history_summary():
    connection = get_connection()
    try:
        return connection.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN exit_time IS NOT NULL AND return_pct IS NOT NULL THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'WIN' THEN 1 ELSE 0 END),
                   AVG(CASE WHEN exit_time IS NOT NULL THEN return_pct END),
                   SUM(CASE WHEN exit_time IS NULL THEN 1 ELSE 0 END)
            FROM screener_history
        """).fetchone()
    finally:
        connection.close()


def close_session_episodes(active_map, exit_time=None):
    """Close open screener entries when the daily scanner list resets."""
    exit_dt = exit_time or datetime.now().astimezone()
    exit_iso = exit_dt.isoformat(timespec="seconds")
    closed = 0
    connection = get_connection()
    try:
        for ticker, row in active_map.items():
            ticker = str(ticker).strip().upper()
            episode = connection.execute("""
                SELECT id, entry_time, entry_price FROM screener_history
                WHERE ticker=? AND exit_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()
            if not episode:
                continue

            exit_price = next((value for value in (
                _number(row.get("Last Price")), _number(row.get("Close"))
            ) if value is not None and value > 0), None)
            episode_id, entry_time, entry_price = episode
            return_pct = ((exit_price / entry_price) - 1) * 100 if exit_price and entry_price else None
            try:
                duration = (exit_dt - datetime.fromisoformat(entry_time)).total_seconds()
            except (TypeError, ValueError):
                duration = None
            outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
            connection.execute("""
                UPDATE screener_history
                SET exit_time=?, exit_price=?, exit_reason='SESSION_END',
                    return_pct=?, duration_seconds=?, outcome=?
                WHERE id=?
            """, (exit_iso, exit_price, return_pct, duration, outcome, episode_id))
            closed += 1

        if closed:
            connection.commit()
    finally:
        connection.close()

    if closed:
        export_screener_history_csv()
    return closed


def backfill_screener_history_from_signal_events(database_file=None):
    """Import old NEW_IN/RE_ENTRY/OUT logs once into episode history."""
    migration_key = "signal_events_to_screener_history_v1"
    connection = get_connection(database_file)
    try:
        if connection.execute(
            "SELECT 1 FROM database_migrations WHERE migration_key = ?",
            (migration_key,),
        ).fetchone():
            return

        events = connection.execute("""
            SELECT id, event_time, ticker, event_type, price, value_bio, rank
            FROM signal_events
            WHERE event_type IN ('NEW_IN', 'RE_ENTRY', 'OUT')
            ORDER BY id
        """).fetchall()

        for event_id, event_time, ticker, event_type, price, value_bio, rank in events:
            ticker = str(ticker or "").strip().upper()
            if not ticker:
                continue

            if event_type in ("NEW_IN", "RE_ENTRY"):
                # Avoid duplicating episodes if a deployment already recorded
                # the same signal in both tables before this migration ran.
                exists = connection.execute("""
                    SELECT 1 FROM screener_history
                    WHERE ticker = ? AND entry_time = ? AND entry_type = ?
                """, (ticker, event_time, event_type)).fetchone()
                if not exists:
                    connection.execute("""
                        INSERT INTO screener_history
                        (ticker, entry_type, entry_time, entry_price, entry_rank, entry_value_bio)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (ticker, event_type, event_time, price, rank, value_bio))
                continue

            episode = connection.execute("""
                SELECT id, entry_time, entry_price FROM screener_history
                WHERE ticker = ? AND exit_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()
            if not episode:
                continue

            episode_id, entry_time, entry_price = episode
            return_pct = ((price / entry_price) - 1) * 100 if price and entry_price else None
            try:
                duration = (datetime.fromisoformat(event_time) - datetime.fromisoformat(entry_time)).total_seconds()
            except (ValueError, TypeError):
                duration = None
            outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
            connection.execute("""
                UPDATE screener_history SET exit_time=?, exit_price=?, exit_reason=?,
                return_pct=?, duration_seconds=?, outcome=? WHERE id=?
            """, (event_time, price, "EXIT=1", return_pct, duration, outcome, episode_id))

        connection.execute(
            "INSERT INTO database_migrations (migration_key, applied_at) VALUES (?, ?)",
            (migration_key, datetime.now().astimezone().isoformat(timespec="seconds")),
        )
        connection.commit()
    finally:
        connection.close()


# ============================================================
# CREATE PERFORMANCE TARGETS
# ============================================================

def create_performance_targets(signal_id, ticker, signal_time,
                               signal_price):

    targets = [
        60,
        300,
        600,
        900,
        1800,
        3600
    ]

    connection = get_connection()
    cursor = connection.cursor()

    from datetime import timedelta

    for seconds in targets:

        target_time = (
            signal_time
            + timedelta(seconds=seconds)
        )

        cursor.execute("""
            INSERT OR IGNORE INTO signal_performance (
                signal_id,
                ticker,
                target_seconds,
                target_time,
                signal_price,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            signal_id,
            ticker,
            seconds,
            target_time.isoformat(
                timespec="seconds"
            ),
            signal_price,
            "PENDING"
        ))

    connection.commit()
    connection.close()


# ============================================================
# GET DUE PERFORMANCE TARGETS
# ============================================================

def get_due_performance_targets():

    now = datetime.now().astimezone()

    connection = get_connection()
    connection.row_factory = sqlite3.Row

    rows = connection.execute("""
        SELECT
            id,
            signal_id,
            ticker,
            target_seconds,
            target_time,
            signal_price
        FROM signal_performance
        WHERE status = 'PENDING'
          AND target_time <= ?
        ORDER BY target_time
    """, (
        now.isoformat(
            timespec="seconds"
        ),
    )).fetchall()

    connection.close()

    return rows


def sample_due_performance(rows, actual_time=None):
    """Measure pending forward-return targets using the latest scan prices."""
    actual_dt = actual_time or datetime.now().astimezone()
    actual_iso = actual_dt.isoformat(timespec="seconds")
    prices = {}
    for row in rows:
        ticker = str(row.get("Ticker", "")).strip().upper()
        price = next((value for value in (
            _number(row.get("Last Price")), _number(row.get("Close"))
        ) if value is not None and value > 0), None)
        if ticker and price is not None:
            prices[ticker] = price

    connection = get_connection()
    try:
        pending = connection.execute("""
            SELECT id, ticker, signal_price, target_time
            FROM signal_performance
            WHERE status = 'PENDING' AND target_time <= ?
        """, (actual_iso,)).fetchall()

        updates = []
        unavailable = []
        for performance_id, ticker, signal_price, target_time in pending:
            measured_price = prices.get(ticker)
            if measured_price is None or not signal_price:
                try:
                    target_dt = datetime.fromisoformat(target_time)
                    if (actual_dt - target_dt).total_seconds() >= 60:
                        unavailable.append((performance_id,))
                except (TypeError, ValueError):
                    unavailable.append((performance_id,))
                continue
            return_pct = ((measured_price / signal_price) - 1) * 100
            updates.append((actual_iso, measured_price, return_pct, performance_id))

        connection.executemany("""
            UPDATE signal_performance
            SET actual_time=?, measured_price=?, return_pct=?, status='DONE'
            WHERE id=?
        """, updates)
        connection.executemany(
            "UPDATE signal_performance SET status='UNAVAILABLE' WHERE id=? AND status='PENDING'",
            unavailable,
        )
        if updates or unavailable:
            connection.commit()
        return len(updates)
    finally:
        connection.close()


# ============================================================
# SAVE PERFORMANCE RESULT
# ============================================================

def save_performance_result(
    performance_id,
    actual_time,
    measured_price,
    signal_price
):

    if (
        measured_price is None
        or signal_price is None
        or signal_price == 0
    ):

        return

    return_pct = (
        (measured_price / signal_price)
        - 1
    ) * 100

    connection = get_connection()

    connection.execute("""
        UPDATE signal_performance
        SET
            actual_time = ?,
            measured_price = ?,
            return_pct = ?,
            status = 'DONE'
        WHERE id = ?
    """, (
        actual_time,
        measured_price,
        return_pct,
        performance_id
    ))

    connection.commit()
    connection.close()


# ============================================================
# MARK PERFORMANCE UNAVAILABLE
# ============================================================

def mark_performance_unavailable(performance_id):

    connection = get_connection()

    connection.execute("""
        UPDATE signal_performance
        SET status = 'UNAVAILABLE'
        WHERE id = ?
    """, (
        performance_id,
    ))

    connection.commit()
    connection.close()
