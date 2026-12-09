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
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_runs_trade_date ON scan_runs(trade_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_observations_run ON scan_observations(scan_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scan_observations_ticker ON scan_observations(ticker, scan_id)")

    _ensure_column(connection, "signal_events", "scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "entry_scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "exit_scan_id", "INTEGER")
    _ensure_column(connection, "screener_history", "max_favorable_pct", "REAL")
    _ensure_column(connection, "screener_history", "max_adverse_pct", "REAL")
    _ensure_column(connection, "screener_history", "highest_price", "REAL")
    _ensure_column(connection, "screener_history", "lowest_price", "REAL")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS buy_list_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS buy_sell_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            buy_time TEXT NOT NULL,
            buy_price REAL,
            sell_time TEXT,
            sell_price REAL,
            sell_reason TEXT,
            return_pct REAL,
            duration_seconds REAL,
            outcome TEXT,
            highest_since_buy REAL,
            lowest_since_buy REAL,
            highest_pct REAL,
            lowest_pct REAL,
            filter_entry_price REAL,
            filter_entry_time TEXT,
            buy_scan_id INTEGER,
            sell_scan_id INTEGER
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_buy_sell_history_ticker_time
        ON buy_sell_history(ticker, buy_time)
    """)
    _ensure_column(connection, "buy_sell_history", "entry_value_rank", "INTEGER")
    _ensure_column(connection, "screener_history", "entry_value_rank", "INTEGER")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS haka_haki_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_time TEXT NOT NULL,
            ticker TEXT NOT NULL,
            signal_type TEXT NOT NULL,
            price REAL,
            vol_15m_pct REAL,
            delta_value_bio REAL,
            haka_now REAL,
            haka_prev REAL,
            delta_haka REAL,
            in_buy_list INTEGER NOT NULL DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_haka_haki_events_time
        ON haka_haki_events(event_time, ticker)
    """)
    _ensure_column(connection, "haka_haki_events", "strength", "TEXT")
    _ensure_column(connection, "haka_haki_events", "haka_val_15m_bio", "REAL")
    _ensure_column(connection, "haka_haki_events", "haki_val_15m_bio", "REAL")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS intraday_5m_bars (
            trade_date TEXT NOT NULL,
            bar_slot TEXT NOT NULL,
            ticker TEXT NOT NULL,
            bar_lot REAL NOT NULL DEFAULT 0,
            bar_value REAL NOT NULL DEFAULT 0,
            open_price REAL,
            close_price REAL,
            cum_volume REAL,
            cum_value REAL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (trade_date, bar_slot, ticker)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_intraday_5m_bars_ticker_date
        ON intraday_5m_bars(ticker, trade_date, bar_slot)
    """)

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

def save_scalping_state(previous_map, seen_tickers, reentered_tickers=None):
    import json

    state_data = {
        "previous_map": previous_map,
        "seen_tickers": sorted(seen_tickers),
        "reentered_tickers": sorted(reentered_tickers or ()),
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




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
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
        return {}, set(), set()

    try:
        state_json, updated_at = row

        if not is_scalping_state_valid(updated_at, now_dt=now_dt):
            print(
                f"INFO: Cache scalping dari {updated_at} telah di-reset (bukan hari ini atau waktu komputer sudah lewat 16.15)."
            )
            clear_scalping_state()
            return {}, set(), set()

        state_data = json.loads(state_json)

        previous_map = state_data.get(
            "previous_map", {}
        )

        seen_tickers = set(
            state_data.get("seen_tickers", [])
        )

        reentered_tickers = set(
            state_data.get("reentered_tickers", [])
        )

        return previous_map, seen_tickers, reentered_tickers

    except (json.JSONDecodeError, TypeError, AttributeError):
        clear_scalping_state()
        print(
            "WARNING: Cache Scalping State tidak dapat dibaca. "
            "State dimulai dari kosong."
        )
        return {}, set(), set()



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
                     entry_value_rank, entry_value_bio, entry_scan_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    ticker, event_type, entry_time,
                    _number(event.get("_event_price")) or _number(event.get("Last Price")) or _number(event.get("Close")),
                    _number(event.get("_rank")),
                    _number(event.get("_market_value_rank")),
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
                highest_price = _number(event.get("_highest_since_entry")) or exit_price
                lowest_price = _number(event.get("_lowest_since_entry")) or exit_price
                max_fav = ((highest_price / entry_price) - 1) * 100 if entry_price and highest_price else None
                max_adv = ((lowest_price / entry_price) - 1) * 100 if entry_price and lowest_price else None
                try:
                    duration = (datetime.fromisoformat(exit_time) - datetime.fromisoformat(entry_time)).total_seconds()
                except (ValueError, TypeError):
                    duration = None
                outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
                connection.execute("""
                    UPDATE screener_history SET exit_time=?, exit_price=?, exit_reason=?,
                    return_pct=?, duration_seconds=?, outcome=?, exit_scan_id=?,
                    highest_price=?, lowest_price=?, max_favorable_pct=?, max_adverse_pct=?
                    WHERE id=?
                """, (
                    exit_time, exit_price, event.get("_exit_reason", "EXIT=1"),
                    return_pct, duration, outcome, scan_id,
                    highest_price, lowest_price, max_fav, max_adv,
                    episode_id,
                ))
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




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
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
            highest_price = _number(row.get("_highest_since_entry")) or exit_price
            lowest_price = _number(row.get("_lowest_since_entry")) or exit_price
            max_fav = ((highest_price / entry_price) - 1) * 100 if entry_price and highest_price else None
            max_adv = ((lowest_price / entry_price) - 1) * 100 if entry_price and lowest_price else None
            try:
                duration = (exit_dt - datetime.fromisoformat(entry_time)).total_seconds()
            except (TypeError, ValueError):
                duration = None
            outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
            connection.execute("""
                UPDATE screener_history
                SET exit_time=?, exit_price=?, exit_reason='SESSION_END',
                    return_pct=?, duration_seconds=?, outcome=?,
                    highest_price=?, lowest_price=?, max_favorable_pct=?, max_adverse_pct=?
                WHERE id=?
            """, (
                exit_iso, exit_price, return_pct, duration, outcome,
                highest_price, lowest_price, max_fav, max_adv, episode_id,
            ))
            closed += 1

        if closed:
            connection.commit()
    finally:
        connection.close()




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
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




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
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


# ============================================================
# GET DAILY STATISTICS SUMMARY
# ============================================================

def get_daily_statistics_summary(target_date=None, database_file=None):
    """
    Hitung ringkasan statistik performa dan sinyal sore hari.
    Mengembalikan data metrik, teks laporan konsol, dan format pesan Telegram.
    """
    db_file = database_file or DATABASE_FILE
    if target_date is None:
        target_date = datetime.now().strftime("%Y-%m-%d")

    connection = get_connection(db_file)
    cursor = connection.cursor()
    try:
        # 1. Total sinyal hari ini
        cursor.execute("""
            SELECT COUNT(*), COUNT(DISTINCT ticker)
            FROM signal_events
            WHERE substr(event_time, 1, 10) = ?
              AND event_type IN ('NEW_IN', 'RE_ENTRY')
        """, (target_date,))
        sig_count, uniq_tickers = cursor.fetchone()
        sig_count = sig_count or 0
        uniq_tickers = uniq_tickers or 0

        # 2. Screener history hari ini
        cursor.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN exit_time IS NOT NULL THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'WIN' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'LOSS' THEN 1 ELSE 0 END),
                   AVG(CASE WHEN exit_time IS NOT NULL THEN return_pct END),
                   AVG(CASE WHEN exit_time IS NOT NULL THEN duration_seconds END),
                   AVG(max_favorable_pct),
                   AVG(max_adverse_pct)
            FROM screener_history
            WHERE substr(entry_time, 1, 10) = ?
        """, (target_date,))
        (
            tot_ep, closed_ep, wins_ep, loss_ep, avg_ret,
            avg_dur_sec, avg_high_pct, avg_low_pct
        ) = cursor.fetchone()
        tot_ep = tot_ep or 0
        closed_ep = closed_ep or 0
        wins_ep = wins_ep or 0
        loss_ep = loss_ep or 0
        win_rate = (wins_ep / closed_ep * 100) if closed_ep > 0 else 0.0
        avg_ret = avg_ret if avg_ret is not None else 0.0
        avg_dur_min = (avg_dur_sec / 60.0) if avg_dur_sec is not None else 0.0
        avg_high_pct = avg_high_pct if avg_high_pct is not None else 0.0
        avg_low_pct = avg_low_pct if avg_low_pct is not None else 0.0

        # 2b. Buy-Sell history hari ini
        cursor.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN sell_time IS NOT NULL THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'WIN' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'LOSS' THEN 1 ELSE 0 END),
                   AVG(CASE WHEN sell_time IS NOT NULL THEN return_pct END),
                   AVG(CASE WHEN sell_time IS NOT NULL THEN duration_seconds END),
                   AVG(highest_pct),
                   AVG(lowest_pct)
            FROM buy_sell_history
            WHERE substr(buy_time, 1, 10) = ?
        """, (target_date,))
        (
            bs_tot, bs_closed, bs_wins, bs_loss, bs_avg_ret,
            bs_avg_dur_sec, bs_avg_high_pct, bs_avg_low_pct
        ) = cursor.fetchone()
        bs_tot = bs_tot or 0
        bs_closed = bs_closed or 0
        bs_wins = bs_wins or 0
        bs_loss = bs_loss or 0
        bs_win_rate = (bs_wins / bs_closed * 100) if bs_closed > 0 else 0.0
        bs_avg_ret = bs_avg_ret if bs_avg_ret is not None else 0.0
        bs_avg_dur_min = (bs_avg_dur_sec / 60.0) if bs_avg_dur_sec is not None else 0.0
        bs_avg_high_pct = bs_avg_high_pct if bs_avg_high_pct is not None else 0.0
        bs_avg_low_pct = bs_avg_low_pct if bs_avg_low_pct is not None else 0.0

        cursor.execute("""
            SELECT ticker, return_pct
            FROM buy_sell_history
            WHERE substr(buy_time, 1, 10) = ? AND return_pct IS NOT NULL
            ORDER BY return_pct DESC LIMIT 1
        """, (target_date,))
        bs_best = cursor.fetchone()
        bs_best_str = f"{bs_best[0]} ({bs_best[1]:+.2f}%)" if bs_best else "-"

        cursor.execute("""
            SELECT ticker, return_pct
            FROM buy_sell_history
            WHERE substr(buy_time, 1, 10) = ? AND return_pct IS NOT NULL
            ORDER BY return_pct ASC LIMIT 1
        """, (target_date,))
        bs_worst = cursor.fetchone()
        bs_worst_str = f"{bs_worst[0]} ({bs_worst[1]:+.2f}%)" if bs_worst else "-"

        # Best dan worst trade hari ini
        cursor.execute("""
            SELECT ticker, return_pct
            FROM screener_history
            WHERE substr(entry_time, 1, 10) = ? AND return_pct IS NOT NULL
            ORDER BY return_pct DESC LIMIT 1
        """, (target_date,))
        best = cursor.fetchone()

        cursor.execute("""
            SELECT ticker, return_pct
            FROM screener_history
            WHERE substr(entry_time, 1, 10) = ? AND return_pct IS NOT NULL
            ORDER BY return_pct ASC LIMIT 1
        """, (target_date,))
        worst = cursor.fetchone()

        # 3. Akumulasi all-time
        cursor.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN exit_time IS NOT NULL THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome = 'WIN' THEN 1 ELSE 0 END),
                   AVG(CASE WHEN exit_time IS NOT NULL THEN return_pct END)
            FROM screener_history
        """)
        all_tot, all_closed, all_wins, all_avg = cursor.fetchone()
        all_tot = all_tot or 0
        all_closed = all_closed or 0
        all_wins = all_wins or 0
        all_wr = (all_wins / all_closed * 100) if all_closed > 0 else 0.0
        all_avg = all_avg if all_avg is not None else 0.0

        best_str = f"{best[0]} ({best[1]:+.2f}%)" if best else "-"
        worst_str = f"{worst[0]} ({worst[1]:+.2f}%)" if worst else "-"

        console_report = (
            f"================================================================================\n"
            f"📊 STATISTIK SESI SORE ({target_date})\n"
            f"================================================================================\n"
            f"🎯 Sinyal Hari Ini:\n"
            f"   • Total Sinyal Masuk : {sig_count} sinyal ({uniq_tickers} ticker unik)\n\n"
            f"📈 Performa Scalping Filter List Hari Ini:\n"
            f"   • Total Episode      : {tot_ep} episode\n"
            f"   • Closed             : {closed_ep} ({wins_ep} Win / {loss_ep} Loss)\n"
            f"   • Win Rate Hari Ini  : {win_rate:.1f}%\n"
            f"   • Avg Return         : {avg_ret:+.2f}%\n"
            f"   • Avg High / Low     : {avg_high_pct:+.2f}% / {avg_low_pct:+.2f}%\n"
            f"   • Avg Durasi         : {avg_dur_min:.1f} menit\n"
            f"   • Best / Worst       : {best_str} / {worst_str}\n\n"
            f"💰 Performa Buy-Sell List Hari Ini:\n"
            f"   • Total Buy-Sell     : {bs_tot} posisi\n"
            f"   • Closed             : {bs_closed} ({bs_wins} Win / {bs_loss} Loss)\n"
            f"   • Win Rate           : {bs_win_rate:.1f}%\n"
            f"   • Avg Return         : {bs_avg_ret:+.2f}%\n"
            f"   • Avg High / Low     : {bs_avg_high_pct:+.2f}% / {bs_avg_low_pct:+.2f}%\n"
            f"   • Avg Durasi         : {bs_avg_dur_min:.1f} menit\n"
            f"   • Best / Worst       : {bs_best_str} / {bs_worst_str}\n\n"
            f"🏆 Akumulasi All-Time (Filter):\n"
            f"   • Total Closed       : {all_closed} episode\n"
            f"   • Win Rate All-Time  : {all_wr:.1f}%\n"
            f"   • Avg Return All-Time: {all_avg:+.2f}%\n"
            f"================================================================================"
        )

        telegram_text = (
            f"📊 <b>REKAP STATISTIK SORE ({target_date})</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 <b>Sinyal Hari Ini:</b> {sig_count} ({uniq_tickers} ticker)\n\n"
            f"📈 <b>Scalping Filter List:</b>\n"
            f"• Closed: <b>{closed_ep}/{tot_ep}</b> ({wins_ep}W / {loss_ep}L) | WR: <b>{win_rate:.1f}%</b>\n"
            f"• Avg Return: <b>{avg_ret:+.2f}%</b> | Durasi: <b>{avg_dur_min:.1f}m</b>\n"
            f"• Avg High/Low: <b>{avg_high_pct:+.2f}%</b> / <b>{avg_low_pct:+.2f}%</b>\n"
            f"• Best/Worst: <b>{best_str}</b> | <b>{worst_str}</b>\n\n"
            f"💰 <b>Buy-Sell List:</b>\n"
            f"• Closed: <b>{bs_closed}/{bs_tot}</b> ({bs_wins}W / {bs_loss}L) | WR: <b>{bs_win_rate:.1f}%</b>\n"
            f"• Avg Return: <b>{bs_avg_ret:+.2f}%</b> | Durasi: <b>{bs_avg_dur_min:.1f}m</b>\n"
            f"• Avg High/Low: <b>{bs_avg_high_pct:+.2f}%</b> / <b>{bs_avg_low_pct:+.2f}%</b>\n"
            f"• Best/Worst: <b>{bs_best_str}</b> | <b>{bs_worst_str}</b>\n\n"
            f"🏆 <b>All-Time Filter:</b> {all_closed} closed | WR <b>{all_wr:.1f}%</b> | Avg <b>{all_avg:+.2f}%</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━"
        )

        return {
            "target_date": target_date,
            "sig_count": sig_count,
            "uniq_tickers": uniq_tickers,
            "total_episodes": tot_ep,
            "closed_episodes": closed_ep,
            "wins": wins_ep,
            "losses": loss_ep,
            "win_rate": win_rate,
            "avg_return": avg_ret,
            "best_trade": best_str,
            "worst_trade": worst_str,
            "all_time_closed": all_closed,
            "all_time_win_rate": all_wr,
            "all_time_avg_return": all_avg,
            "console_report": console_report,
            "telegram_text": telegram_text,
        }
    finally:
        connection.close()


# ============================================================
# PURGE OLD SCAN DATA
# ============================================================

def purge_old_scan_data(days_to_keep=3, run_vacuum=True, database_file=None):
    """
    Auto-purge data observasi scanner (scan_observations & scan_runs) yang lebih lama
    dari days_to_keep hari bursa terakhir.
    Mempertahankan screener_history dan signal_events agar riwayat all-time tetap utuh.
    """
    db_file = Path(database_file or DATABASE_FILE)
    if not db_file.exists():
        return {"status": "SKIPPED", "message": f"Database file {db_file} tidak ditemukan."}

    initial_size_bytes = db_file.stat().st_size
    initial_size_mb = initial_size_bytes / (1024 * 1024)

    conn = sqlite3.connect(str(db_file), isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 30000")
    try:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_scan_runs_trade_date ON scan_runs(trade_date)")
        cursor = conn.cursor()

        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM scan_runs
            WHERE trade_date IS NOT NULL AND trade_date != ''
            ORDER BY trade_date DESC
        """)
        all_dates = [row[0] for row in cursor.fetchall()]

        if len(all_dates) <= days_to_keep:
            return {
                "status": "SKIPPED",
                "message": f"Hanya terdapat {len(all_dates)} hari bursa (<= {days_to_keep} hari). Tidak ada data yang perlu dipurge.",
                "initial_size_mb": initial_size_mb,
                "final_size_mb": initial_size_mb,
                "freed_mb": 0.0,
            }

        purge_dates = all_dates[days_to_keep:]
        total_runs_deleted = 0
        total_obs_deleted = 0

        for p_date in purge_dates:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("""
                DELETE FROM scan_observations
                WHERE scan_id IN (SELECT id FROM scan_runs WHERE trade_date = ?)
            """, (p_date,))
            obs_deleted = cursor.rowcount
            total_obs_deleted += max(0, obs_deleted)

            cursor.execute("DELETE FROM scan_runs WHERE trade_date = ?", (p_date,))
            runs_deleted = cursor.rowcount
            total_runs_deleted += max(0, runs_deleted)

            cursor.execute("COMMIT")
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")

        # Hapus observasi orphaned jika ada
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("DELETE FROM scan_observations WHERE scan_id NOT IN (SELECT id FROM scan_runs)")
        orphans = cursor.rowcount
        if orphans > 0:
            total_obs_deleted += orphans
        cursor.execute("COMMIT")

        cursor.close()

        if run_vacuum:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("VACUUM")
            except sqlite3.OperationalError as vac_err:
                # Jika database sedang dibaca oleh proses lain, lewati vacuum
                print(f"[PURGE VACUUM WARNING] Tidak dapat menjalankan VACUUM saat ini: {vac_err}")

        final_size_bytes = db_file.stat().st_size
        final_size_mb = final_size_bytes / (1024 * 1024)
        freed_mb = max(0.0, initial_size_mb - final_size_mb)

        return {
            "status": "SUCCESS",
            "purged_dates": purge_dates,
            "runs_deleted": total_runs_deleted,
            "observations_deleted": total_obs_deleted,
            "initial_size_mb": initial_size_mb,
            "final_size_mb": final_size_mb,
            "freed_mb": freed_mb,
        }
    finally:
        conn.close()


# ============================================================
# BUY LIST STATE & HISTORY
# ============================================================

def save_buy_list_state(active_buys, blocked_tickers=None, database_file=None):
    payload = {
        "active_buys": active_buys,
        "blocked_tickers": sorted(
            {str(t).strip().upper() for t in (blocked_tickers or ()) if str(t).strip()}
        ),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    connection = get_connection(database_file)
    try:
        connection.execute("""
            INSERT INTO buy_list_state (id, state_json, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
        """, (json.dumps(payload, default=str), payload["updated_at"]))
        connection.commit()
    finally:
        connection.close()




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()


def load_buy_list_state(now_dt=None, database_file=None):
    connection = get_connection(database_file)
    try:
        row = connection.execute(
            "SELECT state_json, updated_at FROM buy_list_state WHERE id=1"
        ).fetchone()
    except sqlite3.OperationalError:
        return {}
    finally:
        connection.close()

    if not row:
        return {}
    state_json, updated_at_str = row
    if not is_scalping_state_valid(updated_at_str, now_dt=now_dt):
        return {}
    try:
        payload = json.loads(state_json)
        return payload.get("active_buys", {})
    except (TypeError, json.JSONDecodeError):
        return {}


def load_buy_list_blocked_tickers(now_dt=None, database_file=None):
    connection = get_connection(database_file)
    try:
        row = connection.execute(
            "SELECT state_json, updated_at FROM buy_list_state WHERE id=1"
        ).fetchone()
    except sqlite3.OperationalError:
        return set()
    finally:
        connection.close()

    if not row:
        return set()
    state_json, updated_at_str = row
    if not is_scalping_state_valid(updated_at_str, now_dt=now_dt):
        return set()
    try:
        payload = json.loads(state_json)
        return {
            str(t).strip().upper()
            for t in payload.get("blocked_tickers", [])
            if str(t).strip()
        }
    except (TypeError, json.JSONDecodeError):
        return set()


def clear_buy_list_state(database_file=None):
    connection = get_connection(database_file)
    try:
        connection.execute("DELETE FROM buy_list_state WHERE id=1")
        connection.commit()
    except sqlite3.OperationalError:
        pass
    finally:
        connection.close()


def save_buy_sell_events(buy_events, scan_id=None, database_file=None):
    new_buys = buy_events.get("new_buys", [])
    sells = buy_events.get("sells", [])
    if not new_buys and not sells:
        return

    connection = get_connection(database_file)
    try:
        for item in new_buys:
            connection.execute("""
                INSERT INTO buy_sell_history
                (ticker, buy_time, buy_price, highest_since_buy, lowest_since_buy,
                 filter_entry_price, filter_entry_time, buy_scan_id, entry_value_rank)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                item.get("ticker"),
                item.get("buy_time"),
                item.get("buy_price"),
                item.get("highest_since_buy"),
                item.get("lowest_since_buy"),
                item.get("filter_entry_price"),
                item.get("filter_entry_time"),
                scan_id,
                _number(item.get("entry_value_rank")),
            ))

        for item in sells:
            ticker = item.get("ticker")
            buy_price = _number(item.get("buy_price"))
            sell_price = _number(item.get("sell_price"))
            highest = _number(item.get("highest_since_buy")) or sell_price
            lowest = _number(item.get("lowest_since_buy")) or sell_price
            return_pct = item.get("return_pct")
            highest_pct = ((highest / buy_price) - 1) * 100 if buy_price and highest else None
            lowest_pct = ((lowest / buy_price) - 1) * 100 if buy_price and lowest else None
            outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None

            open_row = connection.execute("""
                SELECT id FROM buy_sell_history
                WHERE ticker = ? AND sell_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()
            if open_row:
                connection.execute("""
                    UPDATE buy_sell_history
                    SET sell_time=?, sell_price=?, sell_reason=?, return_pct=?,
                        duration_seconds=?, outcome=?, highest_since_buy=?,
                        lowest_since_buy=?, highest_pct=?, lowest_pct=?, sell_scan_id=?
                    WHERE id=?
                """, (
                    item.get("sell_time"), sell_price, item.get("sell_reason"),
                    return_pct, item.get("duration_seconds"), outcome,
                    highest, lowest, highest_pct, lowest_pct, scan_id, open_row[0],
                ))

        connection.commit()
    finally:
        connection.close()




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()


def close_session_buy_sell_episodes(active_buys, exit_time=None, database_file=None):
    if not active_buys:
        return 0
    exit_dt = exit_time or datetime.now().astimezone()
    exit_iso = exit_dt.isoformat(timespec="seconds")
    closed = 0
    connection = get_connection(database_file)
    try:
        for ticker, item in active_buys.items():
            open_row = connection.execute("""
                SELECT id, buy_time, buy_price FROM buy_sell_history
                WHERE ticker=? AND sell_time IS NULL
                ORDER BY id DESC LIMIT 1
            """, (ticker,)).fetchone()
            if not open_row:
                continue
            row_id, buy_time, buy_price = open_row
            sell_price = _number(item.get("last_price")) or _number(item.get("buy_price"))
            highest = _number(item.get("highest_since_buy")) or sell_price
            lowest = _number(item.get("lowest_since_buy")) or sell_price
            return_pct = ((sell_price / buy_price) - 1) * 100 if sell_price and buy_price else None
            highest_pct = ((highest / buy_price) - 1) * 100 if highest and buy_price else None
            lowest_pct = ((lowest / buy_price) - 1) * 100 if lowest and buy_price else None
            try:
                duration = (exit_dt - datetime.fromisoformat(buy_time)).total_seconds()
            except (TypeError, ValueError):
                duration = None
            outcome = "WIN" if return_pct is not None and return_pct > 0 else "LOSS" if return_pct is not None else None
            connection.execute("""
                UPDATE buy_sell_history
                SET sell_time=?, sell_price=?, sell_reason='SESSION_END',
                    return_pct=?, duration_seconds=?, outcome=?,
                    highest_since_buy=?, lowest_since_buy=?, highest_pct=?, lowest_pct=?
                WHERE id=?
            """, (
                exit_iso, sell_price, return_pct, duration, outcome,
                highest, lowest, highest_pct, lowest_pct, row_id,
            ))
            closed += 1
        if closed:
            connection.commit()
    finally:
        connection.close()




def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()
    return closed


def purge_daily_scan_data(target_date=None, run_vacuum=True, database_file=None):
    """
    Bersihkan data scan harian (scan_observations & scan_runs) di akhir hari
    setelah statistik hasil Scalping Filter List & Buy-Sell List direkap.
    """
    return purge_old_scan_data(days_to_keep=0, run_vacuum=run_vacuum, database_file=database_file)


def save_haka_haki_events(events, database_file=None):
    if not events:
        return
    connection = get_connection(database_file)
    try:
        for ev in events:
            connection.execute("""
                INSERT INTO haka_haki_events
                (event_time, ticker, signal_type, price, vol_15m_pct, delta_value_bio,
                 haka_now, haka_prev, delta_haka, strength, haka_val_15m_bio, haki_val_15m_bio, in_buy_list)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ev.get("event_time"),
                ev.get("ticker"),
                ev.get("signal_type"),
                ev.get("price"),
                ev.get("val_15m_pct", ev.get("vol_15m_pct")),
                ev.get("delta_value_bio"),
                ev.get("haka_now"),
                ev.get("haka_prev"),
                ev.get("delta_haka"),
                ev.get("strength"),
                ev.get("haka_val_15m_bio"),
                ev.get("haki_val_15m_bio"),
                ev.get("in_buy_list", 0),
            ))
        connection.commit()
    finally:
        connection.close()


def load_today_haki_counts(trade_date=None, database_file=None):
    """Return {ticker: count} of today's HAKI_SPIKE alerts from haka_haki_events."""
    target_date = trade_date or datetime.now().astimezone().strftime("%Y-%m-%d")
    connection = get_connection(database_file)
    try:
        rows = connection.execute(
            """
            SELECT ticker, COUNT(*) AS cnt
            FROM haka_haki_events
            WHERE signal_type = 'HAKI_SPIKE' AND event_time LIKE ?
            GROUP BY ticker
            """,
            (f"{target_date}%",),
        ).fetchall()
        return {str(r[0]).strip().upper(): int(r[1]) for r in rows if r[0]}
    finally:
        connection.close()


def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()


def save_intraday_5m_bars(bars, database_file=None):
    if not bars:
        return 0
    connection = get_connection(database_file)
    try:
        rows = [
            (
                b.get("trade_date"),
                b.get("bar_slot"),
                b.get("ticker"),
                float(b.get("bar_lot") or 0.0),
                float(b.get("bar_value") or 0.0),
                b.get("open_price"),
                b.get("close_price"),
                b.get("cum_volume"),
                b.get("cum_value"),
                b.get("updated_at") or datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            for b in bars
            if b.get("trade_date") and b.get("bar_slot") and b.get("ticker")
        ]
        if rows:
            connection.executemany("""
                INSERT INTO intraday_5m_bars
                (trade_date, bar_slot, ticker, bar_lot, bar_value, open_price, close_price, cum_volume, cum_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, bar_slot, ticker) DO UPDATE SET
                    bar_lot = excluded.bar_lot,
                    bar_value = excluded.bar_value,
                    open_price = excluded.open_price,
                    close_price = excluded.close_price,
                    cum_volume = excluded.cum_volume,
                    cum_value = excluded.cum_value,
                    updated_at = excluded.updated_at
            """, rows)
            connection.commit()
        return len(rows)
    finally:
        connection.close()


def load_recent_5m_bars(days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(days),),
            ).fetchall()
        ]
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        rows = connection.execute(
            f"""
            SELECT trade_date, bar_slot, ticker, bar_lot, bar_value,
                   open_price, close_price, cum_volume, cum_value, updated_at
            FROM intraday_5m_bars
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC, bar_slot ASC
            """,
            dates,
        ).fetchall()
        return [
            {
                "trade_date": r[0],
                "bar_slot": r[1],
                "ticker": r[2],
                "bar_lot": r[3],
                "bar_value": r[4],
                "open_price": r[5],
                "close_price": r[6],
                "cum_volume": r[7],
                "cum_value": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def prune_intraday_5m_bars(keep_days=2, database_file=None):
    connection = get_connection(database_file)
    try:
        keep_dates = [
            r[0]
            for r in connection.execute(
                "SELECT DISTINCT trade_date FROM intraday_5m_bars ORDER BY trade_date DESC LIMIT ?",
                (int(keep_days),),
            ).fetchall()
        ]
        if not keep_dates:
            return 0
        placeholders = ",".join("?" for _ in keep_dates)
        deleted = connection.execute(
            f"DELETE FROM intraday_5m_bars WHERE trade_date NOT IN ({placeholders})",
            keep_dates,
        ).rowcount
        if deleted:
            connection.commit()
        return deleted
    except sqlite3.OperationalError:
        return 0
    finally:
        connection.close()
