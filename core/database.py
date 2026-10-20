import sqlite3
from pathlib import Path
from datetime import datetime


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_FILE = DATA_DIR / "scalping.db"


# ============================================================
# CONNECTION
# ============================================================

def get_connection():
    DATA_DIR.mkdir(exist_ok=True)

    connection = sqlite3.connect(DATABASE_FILE)

    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=5000")

    return connection


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

def initialize_database():

    connection = get_connection()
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


    connection.commit()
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

    updated_at = datetime.now().astimezone().isoformat(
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


def load_scalping_state():
    import json

    connection = get_connection()

    try:
        row = connection.execute("""
            SELECT state_json
            FROM scalping_state
            WHERE id = 1
        """).fetchone()

    finally:
        connection.close()

    if not row:
        return {}, set()

    try:
        state_data = json.loads(row[0])

        previous_map = state_data.get(
            "previous_map", {}
        )

        seen_tickers = set(
            state_data.get("seen_tickers", [])
        )

        return previous_map, seen_tickers

    except (json.JSONDecodeError, TypeError, AttributeError):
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

def save_event(event_type, row, rank=None):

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

    price = _number(
        row.get("Close")
    )

    value_bio = _number(
        row.get("Value (Bio)")
    )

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
            price,
            value_bio,
            rank,
            range_pct,
            stock_75,
            atr14,
            atr14_pct
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        event_time,
        ticker,
        event_type,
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

def save_events(events):

    saved_signals = []

    # --------------------------------------------------------
    # NEW IN
    # --------------------------------------------------------

    for event in events.get("new_in", []):

        signal_id = save_event(
            "NEW_IN",
            event,
            event.get("_rank")
        )

        if signal_id:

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
            event.get("_rank")
        )

        if signal_id:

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
            event.get("_rank")
        )

    return saved_signals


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