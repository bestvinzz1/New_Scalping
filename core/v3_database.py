"""Isolated SQLite storage for the ScalpingMonitor V3 menu."""

import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
V3_DATABASE_FILE = PROJECT_ROOT / "data" / "scalpingmonitor_v3.db"


def get_v3_connection(database_file: Path | str | None = None) -> sqlite3.Connection:
    path = Path(database_file) if database_file is not None else V3_DATABASE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=10000")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def initialize_v3_database(database_file: Path | str | None = None) -> None:
    connection = get_v3_connection(database_file)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sm_technical_daily (
                ticker TEXT NOT NULL,
                evaluation_date TEXT NOT NULL,
                company_name TEXT,
                close REAL,
                volume REAL,
                daily_value REAL,
                average_daily_value_20d REAL,
                daily_range_pct REAL,
                atr14 REAL,
                atr14_pct REAL,
                ma8 REAL,
                ma13 REAL,
                ma20 REAL,
                ma55 REAL,
                roc1d REAL,
                roc1w REAL,
                roc1m REAL,
                roc3m REAL,
                roc6m REAL,
                rs1d REAL,
                rs1w REAL,
                rs1m REAL,
                rs3m REAL,
                rs6m REAL,
                support1 REAL,
                resistance1 REAL,
                low52w REAL,
                support_source TEXT,
                support_is_52w_low INTEGER,
                ihsg_close REAL,
                ihsg_atr14_pct REAL,
                ihsg_roc1d REAL,
                ihsg_roc1w REAL,
                ihsg_roc1m REAL,
                ihsg_roc3m REAL,
                ihsg_roc6m REAL,
                ihsg_rs1d REAL,
                ihsg_rs1w REAL,
                ihsg_rs1m REAL,
                ihsg_rs3m REAL,
                ihsg_rs6m REAL,
                ihsg_weighted_rs_score REAL,
                source TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (ticker, evaluation_date)
            );
            CREATE INDEX IF NOT EXISTS idx_sm_technical_date
                ON sm_technical_daily(evaluation_date, ticker);

            CREATE TABLE IF NOT EXISTS sm_universe_history (
                evaluation_date TEXT NOT NULL,
                ticker TEXT NOT NULL,
                universe_code TEXT NOT NULL,
                PRIMARY KEY (evaluation_date, ticker)
            );
            CREATE TABLE IF NOT EXISTS sm_rs_ranking_history (
                evaluation_date TEXT NOT NULL,
                ticker TEXT NOT NULL,
                data_status TEXT NOT NULL,
                roc1d REAL, roc1w REAL, roc1m REAL, roc3m REAL, roc6m REAL,
                rs1d REAL, rs1w REAL, rs1m REAL, rs3m REAL, rs6m REAL,
                rank1d INTEGER, rank1w INTEGER, rank1m INTEGER,
                rank3m INTEGER, rank6m INTEGER,
                weighted_rs_score REAL,
                rs_rank INTEGER,
                rs_percentile REAL,
                ihsg_weighted_rs_score REAL,
                rs_difference REAL,
                rs_status TEXT,
                PRIMARY KEY (evaluation_date, ticker)
            );
            CREATE INDEX IF NOT EXISTS idx_sm_rs_rank
                ON sm_rs_ranking_history(evaluation_date, rs_rank);

            CREATE TABLE IF NOT EXISTS sm_index_history (
                evaluation_date TEXT NOT NULL,
                index_symbol TEXT NOT NULL,
                close REAL,
                atr14_pct REAL,
                roc1d REAL, roc1w REAL, roc1m REAL, roc3m REAL, roc6m REAL,
                rs1d REAL, rs1w REAL, rs1m REAL, rs3m REAL, rs6m REAL,
                weighted_rs_score REAL,
                data_status TEXT NOT NULL,
                PRIMARY KEY (evaluation_date, index_symbol)
            );
            CREATE TABLE IF NOT EXISTS sm_watchlist_history (
                evaluation_date TEXT NOT NULL,
                ticker TEXT NOT NULL,
                overall_rank INTEGER,
                weighted_rs_score REAL,
                universe_code TEXT,
                PRIMARY KEY (evaluation_date, ticker)
            );

            CREATE TABLE IF NOT EXISTS sm_live_snapshot (
                ticker TEXT PRIMARY KEY,
                scan_id INTEGER NOT NULL,
                scan_time TEXT NOT NULL,
                last_price REAL,
                row_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sm_trading_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_key TEXT NOT NULL UNIQUE,
                ticker TEXT NOT NULL,
                signal_time TEXT NOT NULL,
                scan_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                row_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sm_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                universe_code TEXT NOT NULL,
                signal_time TEXT,
                entry_time TEXT NOT NULL,
                entry_price REAL NOT NULL,
                initial_sl REAL NOT NULL,
                current_sl REAL NOT NULL,
                initial_risk_per_share REAL NOT NULL,
                initial_lots INTEGER NOT NULL,
                initial_shares INTEGER NOT NULL,
                remaining_shares INTEGER NOT NULL,
                risk_amount REAL NOT NULL,
                allocation_value REAL NOT NULL,
                entry_fee_pct REAL NOT NULL,
                exit_fee_pct REAL NOT NULL,
                entry_fee_remaining REAL NOT NULL,
                realized_pnl REAL NOT NULL DEFAULT 0,
                partial_tp_trigger_r REAL NOT NULL,
                partial_taken INTEGER NOT NULL DEFAULT 0,
                partial_time TEXT,
                partial_price REAL,
                partial_shares INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'OPEN',
                exit_time TEXT,
                exit_price REAL,
                exit_reason TEXT,
                weighted_rs_score REAL,
                ihsg_rs_score REAL,
                rs_difference REAL,
                entry_reason TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_sm_positions_status
                ON sm_positions(status, ticker);
            CREATE TABLE IF NOT EXISTS sm_trade_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                position_id INTEGER NOT NULL,
                ticker TEXT NOT NULL,
                event_time TEXT NOT NULL,
                event_type TEXT NOT NULL,
                price REAL NOT NULL,
                shares INTEGER NOT NULL,
                lots INTEGER NOT NULL,
                fee REAL NOT NULL DEFAULT 0,
                pnl REAL,
                reason TEXT,
                FOREIGN KEY(position_id) REFERENCES sm_positions(id)
            );
            CREATE INDEX IF NOT EXISTS idx_sm_transactions_position
                ON sm_trade_transactions(position_id, event_time);
            CREATE TABLE IF NOT EXISTS sm_trade_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                position_id INTEGER,
                ticker TEXT NOT NULL,
                event_time TEXT NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sm_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sm_scanner_status (
                id INTEGER PRIMARY KEY CHECK(id=1),
                observer_status TEXT NOT NULL DEFAULT 'STOPPED',
                last_scan_id INTEGER,
                last_scan_time TEXT,
                last_success_time TEXT,
                last_error TEXT,
                scan_interval_seconds REAL NOT NULL DEFAULT 2,
                rows_scanned INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            """
        )
        position_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sm_positions)")
        }
        if "signal_time" not in position_columns:
            connection.execute("ALTER TABLE sm_positions ADD COLUMN signal_time TEXT")
            connection.execute("UPDATE sm_positions SET signal_time=entry_time WHERE signal_time IS NULL")
        if "entry_reason" not in position_columns:
            connection.execute("ALTER TABLE sm_positions ADD COLUMN entry_reason TEXT")
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(sm_technical_daily)"
            )
        }
        for column in (
            "average_daily_value_20d", "ihsg_close", "ihsg_atr14_pct",
            "ihsg_roc1d", "ihsg_roc1w", "ihsg_roc1m", "ihsg_roc3m", "ihsg_roc6m",
            "ihsg_rs1d", "ihsg_rs1w", "ihsg_rs1m", "ihsg_rs3m", "ihsg_rs6m",
            "ihsg_weighted_rs_score",
        ):
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE sm_technical_daily ADD COLUMN {column} REAL"
                )
        connection.commit()
    finally:
        connection.close()
