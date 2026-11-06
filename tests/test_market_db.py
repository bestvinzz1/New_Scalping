from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.market_db import (
    initialize_market_database,
    upsert_stock_universe,
    upsert_daily_technical,
    upsert_daily_fundamental,
    upsert_financial_statements,
    query_screener_master,
    get_market_connection,
)
from screeners.screener_engine import ScreenerEngine

def test_database_pipeline():
    test_db = BASE_DIR / "data" / "test_market_data.db"
    if test_db.exists():
        test_db.unlink()

    print("[1] Initializing database...")
    initialize_market_database(test_db)

    print("[2] Inserting test stock universe...")
    upsert_stock_universe([
        {"ticker": "BBCA", "company_name": "Bank Central Asia Tbk", "sector": "Financials", "is_active": 1},
        {"ticker": "ASII", "company_name": "Astra International Tbk", "sector": "Industrials", "is_active": 1},
    ], database_file=test_db)

    print("[3] Inserting test daily technical...")
    upsert_daily_technical([
        {
            "ticker": "BBCA",
            "date": "2026-11-02",
            "open": 10200, "high": 10350, "low": 10150, "close": 10300,
            "volume": 50000000, "value": 515000000000, "today_pct": 1.48,
            "ma20": 10100, "ma50": 9950, "ma100": 9800, "ma200": 9500,
            "supertrend": 10050, "supertrend_dir": 1, "sar": 10000,
            "s1": 10150, "s2": 10000, "r1": 10400, "r2": 10550,
            "high_52w": 10500, "low_52w": 8500,
            "fractal_high": 10350, "fractal_low": 10150,
            "chart_status": "BULLISH BREAK", "rsi14": 58.5, "vma20": 45000000
        },
        {
            "ticker": "ASII",
            "date": "2026-11-02",
            "open": 5100, "high": 5200, "low": 5050, "close": 5150,
            "volume": 20000000, "value": 103000000000, "today_pct": 0.98,
            "ma20": 5100, "ma50": 5050, "ma100": 5200, "ma200": 5300,
            "supertrend": 5250, "supertrend_dir": -1, "sar": 5250,
            "s1": 5050, "s2": 4900, "r1": 5250, "r2": 5400,
            "high_52w": 5800, "low_52w": 4600,
            "fractal_high": 5250, "fractal_low": 5050,
            "chart_status": "BETWEEN FRACTALS", "rsi14": 49.0, "vma20": 18000000
        }
    ], database_file=test_db)

    print("[4] Inserting test daily fundamental...")
    upsert_daily_fundamental([
        {
            "ticker": "BBCA",
            "date": "2026-11-02",
            "market_cap": 1269000000000000,
            "pe_ratio": 24.5, "forward_pe": 22.0, "pbv_ratio": 4.8,
            "ps_ratio": 12.0, "dividend_yield": 2.8, "eps_ttm": 420.0
        },
        {
            "ticker": "ASII",
            "date": "2026-11-02",
            "market_cap": 208000000000000,
            "pe_ratio": 6.8, "forward_pe": 6.5, "pbv_ratio": 0.95,
            "ps_ratio": 0.6, "dividend_yield": 7.5, "eps_ttm": 750.0
        }
    ], database_file=test_db)

    print("[5] Inserting test financial statements...")
    upsert_financial_statements([
        {
            "ticker": "BBCA", "period_year": 2026, "quarter": 2,
            "revenue": 52000000000000, "net_income": 26000000000000,
            "total_assets": 1400000000000000, "total_debt": 200000000000000, "total_equity": 260000000000000,
            "roe": 20.0, "der": 0.77, "net_profit_margin": 50.0
        },
        {
            "ticker": "ASII", "period_year": 2026, "quarter": 2,
            "revenue": 160000000000000, "net_income": 17000000000000,
            "total_assets": 420000000000000, "total_debt": 180000000000000, "total_equity": 240000000000000,
            "roe": 14.1, "der": 0.75, "net_profit_margin": 10.6
        }
    ], database_file=test_db)

    print("[6] Querying v_screener_master...")
    df = query_screener_master(database_file=test_db)
    print(df[["ticker", "close", "ma200", "supertrend_dir", "pe_ratio", "pbv_ratio", "roe"]])

    print("[7] Testing ScreenerEngine...")
    engine = ScreenerEngine(db_path=test_db)
    uptrend = engine.screen_trend_following()
    print("Trend Following Screener Result:", uptrend["ticker"].tolist())
    assert "BBCA" in uptrend["ticker"].tolist(), "BBCA should pass trend screener"

    value = engine.screen_value_growth(max_pe=10, max_pbv=1.2)
    print("Value Investing Screener Result:", value["ticker"].tolist())
    assert "ASII" in value["ticker"].tolist(), "ASII should pass value screener"

    print("\n[ALL TESTS PASSED!]")
    
    # Clean up test DB
    test_db.unlink(missing_ok=True)

if __name__ == "__main__":
    test_database_pipeline()

