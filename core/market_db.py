import sqlite3
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MARKET_DB_FILE = DATA_DIR / "market_data.db"


# ============================================================
# CONNECTION
# ============================================================

def get_market_connection(database_file: Optional[Path] = None) -> sqlite3.Connection:
    """
    Membuka koneksi SQLite untuk market_data.db dengan mode WAL
    untuk performa baca/tulis tinggi.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db_path = database_file or MARKET_DB_FILE
    
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.row_factory = sqlite3.Row
    return conn


# ============================================================
# DATABASE INITIALIZATION & SCHEMA
# ============================================================

def initialize_market_database(database_file: Optional[Path] = None):
    """
    Inisialisasi tabel, indeks, dan SQL View untuk Technical & Fundamental Data.
    """
    conn = get_market_connection(database_file)
    cursor = conn.cursor()

    # 1. STOCK UNIVERSE (Master Data Saham IDX)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS stock_universe (
            ticker TEXT PRIMARY KEY,
            company_name TEXT,
            sector TEXT,
            subsector TEXT,
            shares_outstanding REAL,
            is_active INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
    """)

    # 2. DAILY TECHNICAL (Data EOD Kalkulasi AmiBroker)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS daily_technical (
            ticker TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            value REAL,
            today_pct REAL,
            ma20 REAL,
            ma50 REAL,
            ma100 REAL,
            ma200 REAL,
            supertrend REAL,
            supertrend_dir INTEGER,
            sar REAL,
            s1 REAL,
            s2 REAL,
            r1 REAL,
            r2 REAL,
            high_52w REAL,
            low_52w REAL,
            fractal_high REAL,
            fractal_low REAL,
            chart_status TEXT,
            rsi14 REAL,
            vma20 REAL,
            range_pct REAL,
            atr14 REAL,
            atr14_pct REAL,
            daily_value REAL,
            ma8_daily REAL,
            universe_code TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (ticker, date)
        )
    """)
    daily_technical_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(daily_technical)")
    }
    added_daily_value = "daily_value" not in daily_technical_columns
    for column, column_type in (
        ("range_pct", "REAL"),
        ("atr14", "REAL"),
        ("atr14_pct", "REAL"),
        ("daily_value", "REAL"),
        ("ma8_daily", "REAL"),
        ("universe_code", "TEXT"),
    ):
        if column not in daily_technical_columns:
            cursor.execute(
                f"ALTER TABLE daily_technical ADD COLUMN {column} {column_type}"
            )
    if added_daily_value:
        cursor.execute(
            "UPDATE daily_technical SET daily_value=value WHERE daily_value IS NULL"
        )
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS universe_rank_cache (
            ticker TEXT PRIMARY KEY,
            source_date TEXT NOT NULL,
            source_updated_at TEXT NOT NULL,
            universe_code TEXT NOT NULL,
            return_1m REAL,
            return_3m REAL,
            return_6m REAL,
            computed_at TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS universe_rank_cache_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            source_date TEXT NOT NULL,
            source_updated_at TEXT NOT NULL,
            computed_at TEXT NOT NULL
        )
    """)

    # 3. DAILY FUNDAMENTAL (Valuasi Harian)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS daily_fundamental (
            ticker TEXT NOT NULL,
            date TEXT NOT NULL,
            market_cap REAL,
            pe_ratio REAL,
            forward_pe REAL,
            pbv_ratio REAL,
            ps_ratio REAL,
            dividend_yield REAL,
            eps_ttm REAL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (ticker, date)
        )
    """)

    # 4. FINANCIAL STATEMENTS (Laporan Keuangan Kuartalan / Tahunan)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS financial_statements (
            ticker TEXT NOT NULL,
            period_year INTEGER NOT NULL,
            quarter INTEGER NOT NULL,   -- 1-4 = quarter, 0 = full year
            revenue REAL,
            gross_profit REAL,
            operating_profit REAL,
            net_income REAL,
            total_assets REAL,
            total_debt REAL,
            total_equity REAL,
            operating_cash_flow REAL,
            roe REAL,
            roa REAL,
            der REAL,
            net_profit_margin REAL,
            eps REAL,
            report_date TEXT,
            currency TEXT,
            is_annualized INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            PRIMARY KEY (ticker, period_year, quarter)
        )
    """)
    statement_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(financial_statements)")
    }
    if "is_annualized" not in statement_columns:
        cursor.execute(
            "ALTER TABLE financial_statements "
            "ADD COLUMN is_annualized INTEGER NOT NULL DEFAULT 0"
        )
    if "currency" not in statement_columns:
        cursor.execute("ALTER TABLE financial_statements ADD COLUMN currency TEXT")

    # --------------------------------------------------------
    # INDEXES
    # --------------------------------------------------------
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_tech_date ON daily_technical(date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_tech_ticker ON daily_technical(ticker)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_tech_date_ticker ON daily_technical(date, ticker)")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_fund_date ON daily_fundamental(date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_fund_ticker ON daily_fundamental(ticker)")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_fin_stmt_ticker ON financial_statements(ticker)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_fin_stmt_period ON financial_statements(period_year, quarter)")

    # --------------------------------------------------------
    # SQL VIEW: v_screener_master
    # Menggabungkan data technical harian terakhir dengan rasio
    # fundamental terkini dan laporan keuangan terakhir.
    # --------------------------------------------------------
    cursor.execute("DROP VIEW IF EXISTS v_screener_master")
    cursor.execute("""
        CREATE VIEW v_screener_master AS
        WITH latest_tech AS (
            SELECT t.*
            FROM daily_technical t
            INNER JOIN (
                SELECT ticker, MAX(date) AS max_date
                FROM daily_technical
                GROUP BY ticker
            ) latest ON t.ticker = latest.ticker AND t.date = latest.max_date
        ),
        latest_fund AS (
            SELECT f.*
            FROM daily_fundamental f
            INNER JOIN (
                SELECT ticker, MAX(date) AS max_date
                FROM daily_fundamental
                GROUP BY ticker
            ) lf ON f.ticker = lf.ticker AND f.date = lf.max_date
        ),
        latest_stmt AS (
            SELECT s.*
            FROM financial_statements s
            INNER JOIN (
                SELECT ticker, MAX(period_year * 10 + quarter) AS max_period
                FROM financial_statements
                GROUP BY ticker
            ) ls ON s.ticker = ls.ticker AND (s.period_year * 10 + s.quarter) = ls.max_period
        )
        SELECT
            u.ticker,
            u.company_name,
            u.sector,
            u.subsector,
            -- Technical metrics
            t.date AS tech_date,
            t.close,
            t.open,
            t.high,
            t.low,
            t.volume,
            t.value,
            t.today_pct,
            t.ma20,
            t.ma50,
            t.ma100,
            t.ma200,
            t.supertrend,
            t.supertrend_dir,
            t.sar,
            t.s1,
            t.s2,
            t.r1,
            t.r2,
            t.high_52w,
            t.low_52w,
            t.chart_status,
            t.rsi14,
            t.vma20,
            t.range_pct,
            t.atr14,
            t.atr14_pct,
            t.daily_value,
            t.ma8_daily,
            t.universe_code,
            -- Fundamental daily metrics
            f.date AS fund_date,
            f.market_cap,
            f.pe_ratio,
            f.forward_pe,
            f.pbv_ratio,
            f.ps_ratio,
            f.dividend_yield,
            f.eps_ttm,
            -- Financial statement metrics
            s.period_year AS stmt_year,
            s.quarter AS stmt_quarter,
            s.revenue,
            s.gross_profit,
            s.operating_profit,
            s.net_income,
            s.total_assets,
            s.total_debt,
            s.total_equity,
            s.operating_cash_flow,
            s.roe,
            s.roa,
            s.der,
            s.net_profit_margin,
            s.currency,
            s.is_annualized
        FROM stock_universe u
        LEFT JOIN latest_tech t ON u.ticker = t.ticker
        LEFT JOIN latest_fund f ON u.ticker = f.ticker
        LEFT JOIN latest_stmt s ON u.ticker = s.ticker
        WHERE u.is_active = 1
    """)

    conn.commit()
    conn.close()


# ============================================================
# UPSERT FUNCTIONS
# ============================================================

def upsert_stock_universe(
    rows: List[Dict[str, Any]],
    database_file: Optional[Path] = None,
    replace: bool = False,
) -> int:
    """
    Insert atau Update data master ticker di stock_universe.
    """
    if not rows:
        return 0
    now_str = datetime.now().isoformat()
    conn = get_market_connection(database_file)
    cursor = conn.cursor()

    query = """
        INSERT INTO stock_universe (ticker, company_name, sector, subsector, shares_outstanding, is_active, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker) DO UPDATE SET
            company_name = COALESCE(excluded.company_name, stock_universe.company_name),
            sector = COALESCE(excluded.sector, stock_universe.sector),
            subsector = COALESCE(excluded.subsector, stock_universe.subsector),
            shares_outstanding = COALESCE(excluded.shares_outstanding, stock_universe.shares_outstanding),
            is_active = excluded.is_active,
            updated_at = excluded.updated_at
    """
    payload = [
        (
            r.get("ticker", "").strip().upper(),
            r.get("company_name"),
            r.get("sector"),
            r.get("subsector"),
            r.get("shares_outstanding"),
            r.get("is_active", 1),
            now_str
        )
        for r in rows if r.get("ticker")
    ]
    if replace:
        cursor.execute("UPDATE stock_universe SET is_active = 0")
    cursor.executemany(query, payload)
    conn.commit()
    conn.close()
    return len(payload)


def upsert_daily_technical(rows: List[Dict[str, Any]], database_file: Optional[Path] = None) -> int:
    """
    Insert atau Update baris data teknikal EOD dari AmiBroker.
    """
    if not rows:
        return 0
    now_str = datetime.now().isoformat()
    conn = get_market_connection(database_file)
    cursor = conn.cursor()

    query = """
        INSERT INTO daily_technical (
            ticker, date, open, high, low, close, volume, value, today_pct,
            ma20, ma50, ma100, ma200, supertrend, supertrend_dir, sar,
            s1, s2, r1, r2, high_52w, low_52w, fractal_high, fractal_low,
            chart_status, rsi14, vma20, range_pct, atr14, atr14_pct,
            daily_value, ma8_daily, universe_code,
            created_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        ON CONFLICT(ticker, date) DO UPDATE SET
            open = excluded.open,
            high = excluded.high,
            low = excluded.low,
            close = excluded.close,
            volume = excluded.volume,
            value = excluded.value,
            today_pct = excluded.today_pct,
            ma20 = excluded.ma20,
            ma50 = excluded.ma50,
            ma100 = excluded.ma100,
            ma200 = excluded.ma200,
            supertrend = excluded.supertrend,
            supertrend_dir = excluded.supertrend_dir,
            sar = excluded.sar,
            s1 = excluded.s1,
            s2 = excluded.s2,
            r1 = excluded.r1,
            r2 = excluded.r2,
            high_52w = excluded.high_52w,
            low_52w = excluded.low_52w,
            fractal_high = excluded.fractal_high,
            fractal_low = excluded.fractal_low,
            chart_status = excluded.chart_status,
            rsi14 = excluded.rsi14,
            vma20 = excluded.vma20,
            range_pct = excluded.range_pct,
            atr14 = excluded.atr14,
            atr14_pct = excluded.atr14_pct,
            daily_value = COALESCE(excluded.daily_value, excluded.value),
            ma8_daily = COALESCE(excluded.ma8_daily, daily_technical.ma8_daily),
            universe_code = COALESCE(excluded.universe_code, daily_technical.universe_code),
            created_at = excluded.created_at
    """

    payload = []
    tickers = set()
    for r in rows:
        ticker = r.get("ticker", "").strip().upper()
        date_val = r.get("date", "").strip()
        if not ticker or not date_val:
            continue
        tickers.add(ticker)
        payload.append((
            ticker,
            date_val,
            r.get("open"),
            r.get("high"),
            r.get("low"),
            r.get("close"),
            r.get("volume"),
            r.get("value"),
            r.get("today_pct"),
            r.get("ma20"),
            r.get("ma50"),
            r.get("ma100"),
            r.get("ma200"),
            r.get("supertrend"),
            r.get("supertrend_dir"),
            r.get("sar"),
            r.get("s1"),
            r.get("s2"),
            r.get("r1"),
            r.get("r2"),
            r.get("high_52w"),
            r.get("low_52w"),
            r.get("fractal_high"),
            r.get("fractal_low"),
            r.get("chart_status"),
            r.get("rsi14"),
            r.get("vma20"),
            r.get("range_pct"),
            r.get("atr14"),
            r.get("atr14_pct"),
            r.get("daily_value", r.get("value")),
            r.get("ma8_daily"),
            r.get("universe_code"),
            now_str
        ))

    cursor.executemany(query, payload)
    for ticker in tickers:
        recent_closes = cursor.execute(
            """SELECT date, close FROM daily_technical
               WHERE ticker=? AND close IS NOT NULL
               ORDER BY date DESC LIMIT 8""",
            (ticker,),
        ).fetchall()
        if len(recent_closes) == 8:
            ma8 = sum(float(row["close"]) for row in recent_closes) / 8
            cursor.execute(
                """UPDATE daily_technical SET ma8_daily=?
                   WHERE ticker=? AND date=?""",
                (ma8, ticker, recent_closes[0]["date"]),
            )
    conn.commit()
    conn.close()
    return len(payload)


def upsert_daily_fundamental(rows: List[Dict[str, Any]], database_file: Optional[Path] = None) -> int:
    """
    Insert atau Update data rasio fundamental harian (PE, PBV, MktCap, DY, EPS).
    """
    if not rows:
        return 0
    now_str = datetime.now().isoformat()
    conn = get_market_connection(database_file)
    cursor = conn.cursor()

    query = """
        INSERT INTO daily_fundamental (
            ticker, date, market_cap, pe_ratio, forward_pe, pbv_ratio,
            ps_ratio, dividend_yield, eps_ttm, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker, date) DO UPDATE SET
            market_cap = excluded.market_cap,
            pe_ratio = excluded.pe_ratio,
            forward_pe = excluded.forward_pe,
            pbv_ratio = excluded.pbv_ratio,
            ps_ratio = excluded.ps_ratio,
            dividend_yield = excluded.dividend_yield,
            eps_ttm = excluded.eps_ttm,
            created_at = excluded.created_at
    """

    payload = []
    for r in rows:
        ticker = r.get("ticker", "").strip().upper()
        date_val = r.get("date", "").strip()
        if not ticker or not date_val:
            continue
        payload.append((
            ticker,
            date_val,
            r.get("market_cap"),
            r.get("pe_ratio"),
            r.get("forward_pe"),
            r.get("pbv_ratio"),
            r.get("ps_ratio"),
            r.get("dividend_yield"),
            r.get("eps_ttm"),
            now_str
        ))

    cursor.executemany(query, payload)
    conn.commit()
    conn.close()
    return len(payload)


def upsert_financial_statements(rows: List[Dict[str, Any]], database_file: Optional[Path] = None) -> int:
    """
    Insert atau Update data laporan keuangan kuartalan / tahunan.
    """
    if not rows:
        return 0
    now_str = datetime.now().isoformat()
    conn = get_market_connection(database_file)
    cursor = conn.cursor()

    query = """
        INSERT INTO financial_statements (
            ticker, period_year, quarter, revenue, gross_profit, operating_profit,
            net_income, total_assets, total_debt, total_equity, operating_cash_flow,
            roe, roa, der, net_profit_margin, eps, report_date, currency,
            is_annualized, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker, period_year, quarter) DO UPDATE SET
            revenue = excluded.revenue,
            gross_profit = excluded.gross_profit,
            operating_profit = excluded.operating_profit,
            net_income = excluded.net_income,
            total_assets = excluded.total_assets,
            total_debt = excluded.total_debt,
            total_equity = excluded.total_equity,
            operating_cash_flow = excluded.operating_cash_flow,
            roe = excluded.roe,
            roa = excluded.roa,
            der = excluded.der,
            net_profit_margin = excluded.net_profit_margin,
            eps = excluded.eps,
            report_date = excluded.report_date,
            currency = excluded.currency,
            is_annualized = excluded.is_annualized,
            created_at = excluded.created_at
    """

    payload = []
    actual_annual_rows = {
        (r.get("ticker", "").strip().upper(), int(r["period_year"]))
        for r in rows
        if r.get("ticker")
        and r.get("period_year") is not None
        and int(r.get("quarter", -1)) == 0
        and not r.get("is_annualized", False)
    }
    annualized_tickers = {
        r.get("ticker", "").strip().upper()
        for r in rows
        if r.get("ticker")
        and r.get("period_year") is not None
        and int(r.get("quarter", -1)) == 0
        and r.get("is_annualized", False)
    }
    existing_actual_rows = set()
    if annualized_tickers:
        existing_actual_rows = {
            (row["ticker"], row["period_year"])
            for row in cursor.execute(
                """SELECT ticker, period_year FROM financial_statements
                   WHERE quarter = 0 AND is_annualized = 0"""
            )
        }

    for r in rows:
        ticker = r.get("ticker", "").strip().upper()
        year = r.get("period_year")
        quarter = r.get("quarter")
        if not ticker or year is None or quarter is None:
            continue
        annual_key = (ticker, int(year))
        if (
            int(quarter) == 0
            and r.get("is_annualized", False)
            and (
                annual_key in existing_actual_rows
                or annual_key in actual_annual_rows
            )
        ):
            continue
        payload.append((
            ticker,
            int(year),
            int(quarter),
            r.get("revenue"),
            r.get("gross_profit"),
            r.get("operating_profit"),
            r.get("net_income"),
            r.get("total_assets"),
            r.get("total_debt"),
            r.get("total_equity"),
            r.get("operating_cash_flow"),
            r.get("roe"),
            r.get("roa"),
            r.get("der"),
            r.get("net_profit_margin"),
            r.get("eps"),
            r.get("report_date"),
            r.get("currency"),
            int(bool(r.get("is_annualized", False))),
            now_str
        ))

    cursor.executemany(query, payload)
    conn.commit()
    conn.close()
    return len(payload)


# ============================================================
# QUERY HELPERS
# ============================================================

def query_screener_master(where_clause: Optional[str] = None, params: Optional[tuple] = None, database_file: Optional[Path] = None) -> pd.DataFrame:
    """
    Mengambil data snapshot screener dari view v_screener_master sebagai DataFrame.
    """
    conn = get_market_connection(database_file)
    sql = "SELECT * FROM v_screener_master"
    if where_clause:
        sql += f" WHERE {where_clause}"
    
    try:
        df = pd.read_sql_query(sql, conn, params=params)
        return df
    finally:
        conn.close()


def get_active_tickers(database_file: Optional[Path] = None) -> List[str]:
    """
    Mengambil daftar semua ticker aktif di stock_universe.
    """
    conn = get_market_connection(database_file)
    cursor = conn.cursor()
    cursor.execute("SELECT ticker FROM stock_universe WHERE is_active = 1 ORDER BY ticker ASC")
    rows = cursor.fetchall()
    conn.close()
    return [r[0] for r in rows]
