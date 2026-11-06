from pathlib import Path
from typing import Optional, List, Dict, Any
import pandas as pd
import sqlite3

from core.market_db import (
    get_market_connection,
    query_screener_master,
    MARKET_DB_FILE,
)


class ScreenerEngine:
    """
    High-level engine untuk memanggil dataset Technical & Fundamental
    tanpa perlu menulis query SQL panjang berulang kali.
    """

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or MARKET_DB_FILE

    def get_snapshot(self, where_clause: Optional[str] = None, params: Optional[tuple] = None) -> pd.DataFrame:
        """
        Mengambil snapshot gabungan Technical + Fundamental terakhir.
        """
        return query_screener_master(where_clause=where_clause, params=params, database_file=self.db_path)

    def screen_trend_following(
        self,
        min_value_bio: float = 5.0,
        above_ma200: bool = True,
        above_ma50: bool = True,
        supertrend_bullish: bool = True,
        min_rsi: float = 40.0,
        max_rsi: float = 70.0
    ) -> pd.DataFrame:
        """
        Screener Swing / Trend Following:
        - Saham di atas MA200 dan MA50
        - Supertrend Bullish (arah 1)
        - RSI di area momentum sehat (40 - 70)
        - Likuiditas memadai (min_value_bio)
        """
        clauses = []
        if min_value_bio > 0:
            clauses.append(f"value >= {min_value_bio * 1_000_000_000}")
        if above_ma200:
            clauses.append("close > ma200")
        if above_ma50:
            clauses.append("close > ma50")
        if supertrend_bullish:
            clauses.append("supertrend_dir = 1")
        if min_rsi is not None:
            clauses.append(f"rsi14 >= {min_rsi}")
        if max_rsi is not None:
            clauses.append(f"rsi14 <= {max_rsi}")

        where_str = " AND ".join(clauses) if clauses else None
        df = self.get_snapshot(where_clause=where_str)
        if not df.empty and "value" in df.columns:
            df = df.sort_values(by="value", ascending=False)
        return df

    def screen_value_growth(
        self,
        max_pe: float = 15.0,
        max_pbv: float = 2.0,
        min_roe: float = 10.0,
        max_der: float = 1.5,
        above_ma200: bool = False
    ) -> pd.DataFrame:
        """
        Screener Value & Growth Investing (GARP):
        - PE murah (< max_pe) & PBV wajar (< max_pbv)
        - Profitabilitas bagus (ROE >= min_roe)
        - Utang sehat (DER <= max_der)
        - Opsional: Filter tren teknikal di atas MA200
        """
        clauses = [
            f"pe_ratio > 0 AND pe_ratio <= {max_pe}",
            f"pbv_ratio > 0 AND pbv_ratio <= {max_pbv}",
            f"roe >= {min_roe}",
            f"der <= {max_der}",
        ]
        if above_ma200:
            clauses.append("close > ma200")

        where_str = " AND ".join(clauses)
        df = self.get_snapshot(where_clause=where_str)
        if not df.empty and "roe" in df.columns:
            df = df.sort_values(by="roe", ascending=False)
        return df

    def screen_fractal_breakout(self, min_value_bio: float = 2.0) -> pd.DataFrame:
        """
        Screener Breakout Fractal Resistance:
        - Saham dengan status BULLISH BREAK atau Close > Resistance 1
        """
        clauses = [
            f"value >= {min_value_bio * 1_000_000_000}",
            "(chart_status = 'BULLISH BREAK' OR (r1 > 0 AND close >= r1))"
        ]
        where_str = " AND ".join(clauses)
        df = self.get_snapshot(where_clause=where_str)
        if not df.empty and "today_pct" in df.columns:
            df = df.sort_values(by="today_pct", ascending=False)
        return df

    def get_ticker_history(self, ticker: str, days: int = 250) -> pd.DataFrame:
        """
        Mengambil deret waktu (time-series) riwayat teknikal + valuasi suatu saham
        untuk keperluan charting, analisa mendalam, atau backtesting.
        """
        clean_ticker = ticker.strip().upper()
        conn = get_market_connection(self.db_path)
        sql = """
            SELECT 
                t.*,
                f.market_cap,
                f.pe_ratio,
                f.pbv_ratio,
                f.dividend_yield
            FROM daily_technical t
            LEFT JOIN daily_fundamental f ON t.ticker = f.ticker AND t.date = f.date
            WHERE t.ticker = ?
            ORDER BY t.date DESC
            LIMIT ?
        """
        try:
            df = pd.read_sql_query(sql, conn, params=(clean_ticker, days))
            if not df.empty and "date" in df.columns:
                df = df.sort_values(by="date", ascending=True).reset_index(drop=True)
            return df
        finally:
            conn.close()


# ============================================================
# CONVENIENCE FUNCTION
# ============================================================

def load_screener(filter_sql: Optional[str] = None) -> pd.DataFrame:
    """
    Fungsi instan untuk project lain yang ingin memanggil data:
    from screeners.screener_engine import load_screener
    df = load_screener("close > ma200 AND pbv_ratio < 1.5")
    """
    engine = ScreenerEngine()
    return engine.get_snapshot(where_clause=filter_sql)

