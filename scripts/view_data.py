import argparse
import sqlite3
import sys
from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.market_db import MARKET_DB_FILE, get_market_connection, query_screener_master


def format_currency_bio(val):
    if val is None or pd.isna(val):
        return "-"
    return f"Rp {val / 1_000_000_000:,.1f} M"


def format_currency_trio(val):
    if val is None or pd.isna(val):
        return "-"
    return f"Rp {val / 1_000_000_000_000:,.2f} T"


def view_screener_snapshot(limit: int = 20):
    print("\n" + "=" * 90)
    print(f" SNAPSHOT SCREENER MASTER (Top {limit} Saham)")
    print("=" * 90)
    df = query_screener_master()
    if df.empty:
        print("Database masih kosong. Jalankan sinkronisasi data terlebih dahulu.")
        return

    cols = ["ticker", "company_name", "close", "ma200", "supertrend_dir", "pe_ratio", "pbv_ratio", "roe", "der"]
    available_cols = [c for c in cols if c in df.columns]
    
    print(df[available_cols].head(limit).to_string(index=False))


def view_ticker_detail(ticker: str):
    ticker = ticker.strip().upper()
    print("\n" + "=" * 90)
    print(f" DETAIL DATA FUNDAMENTAL & TEKNIKAL: {ticker}")
    print("=" * 90)
    
    conn = get_market_connection()
    
    # 1. Rasio Harian Terakhir
    fund_df = pd.read_sql_query(
        "SELECT * FROM daily_fundamental WHERE ticker = ? ORDER BY date DESC LIMIT 5",
        conn, params=(ticker,)
    )
    print("\n[1] Rasio Valuasi Terkini:")
    if not fund_df.empty:
        print(fund_df[["date", "market_cap", "pe_ratio", "pbv_ratio", "dividend_yield", "eps_ttm"]].to_string(index=False))
    else:
        print("Belum ada data valuasi harian.")

    # 2. Laporan Keuangan Tahunan (5 Tahun Terakhir)
    annual_df = pd.read_sql_query(
        """SELECT period_year, revenue, gross_profit, operating_profit, net_income, 
                  total_assets, total_debt, total_equity, roe, der, net_profit_margin 
           FROM financial_statements 
           WHERE ticker = ? AND quarter = 0 
           ORDER BY period_year DESC""",
        conn, params=(ticker,)
    )
    print("\n[2] Laporan Keuangan Tahunan (5 Tahun Terakhir / Full Year):")
    if not annual_df.empty:
        # Format nilai triliun untuk display rapi
        display_df = annual_df.copy()
        for col in ["revenue", "net_income", "total_assets", "total_debt", "total_equity"]:
            display_df[col] = display_df[col].apply(format_currency_trio)
        print(display_df.to_string(index=False))
    else:
        print("Belum ada data laporan tahunan.")

    # 3. Laporan Keuangan Kuartalan
    quarterly_df = pd.read_sql_query(
        """SELECT period_year, quarter, report_date, revenue, net_income, roe, der 
           FROM financial_statements 
           WHERE ticker = ? AND quarter > 0 
           ORDER BY period_year DESC, quarter DESC""",
        conn, params=(ticker,)
    )
    print("\n[3] Laporan Keuangan Kuartalan (Q1 - Q4):")
    if not quarterly_df.empty:
        display_q = quarterly_df.copy()
        for col in ["revenue", "net_income"]:
            display_q[col] = display_q[col].apply(format_currency_trio)
        print(display_q.to_string(index=False))
    else:
        print("Belum ada data kuartalan.")

    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Market Database Viewer")
    parser.add_argument("--ticker", type=str, help="Lihat detail histori 5 tahun saham tertentu (e.g. BBCA, BBRI)")
    parser.add_argument("--screener", action="store_true", help="Lihat snapshot gabungan seluruh saham")
    parser.add_argument("--limit", type=int, default=20, help="Jumlah baris snapshot")

    args = parser.parse_args()
    if args.ticker:
        view_ticker_detail(args.ticker)
    else:
        view_screener_snapshot(args.limit)

