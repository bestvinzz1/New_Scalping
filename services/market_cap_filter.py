"""Market Cap filter (>= 1 Triliun Rupiah) backed by SQLite cache + Yahoo Finance."""

from datetime import datetime
import time

try:
    import yfinance as yf
except ImportError:
    yf = None

from core.market_db import (
    MARKET_DB_FILE,
    get_market_connection,
    initialize_market_database,
    upsert_daily_fundamental,
    upsert_stock_universe,
)

MIN_MARKET_CAP_RP = 1_000_000_000_000.0  # 1 Triliun Rupiah
RETRY_MISSING_SECONDS = 3600.0


def _default_yahoo_fetcher(ticker):
    """Fetch (shares_outstanding, market_cap) for an IDX ticker from Yahoo Finance."""
    if yf is None:
        return None, None

    yf_symbol = ticker if ticker.endswith(".JK") else f"{ticker}.JK"
    shares = None
    market_cap = None

    t = yf.Ticker(yf_symbol)
    try:
        fast = getattr(t, "fast_info", None)
        if fast is not None:
            shares = fast.get("shares") if hasattr(fast, "get") else getattr(fast, "shares", None)
            market_cap = fast.get("marketCap") if hasattr(fast, "get") else getattr(fast, "marketCap", None)
    except Exception:
        pass

    if (shares is None or shares <= 0) or (market_cap is None or market_cap <= 0):
        try:
            info = t.info or {}
            if shares is None or shares <= 0:
                shares = info.get("sharesOutstanding")
            if market_cap is None or market_cap <= 0:
                market_cap = info.get("marketCap")
        except Exception:
            pass

    shares_val = float(shares) if shares and float(shares) > 0 else None
    mcap_val = float(market_cap) if market_cap and float(market_cap) > 0 else None
    return shares_val, mcap_val


class MarketCapFilter:
    """
    Filter saham dengan Market Cap >= 1 Triliun Rupiah.
    Menggunakan cache SQLite (stock_universe & daily_fundamental) dan
    mengambil data on-demand dari Yahoo Finance jika belum tersimpan.
    """

    def __init__(
        self,
        database_file=None,
        min_market_cap_rp=MIN_MARKET_CAP_RP,
        fetcher=None,
        fail_open=True,
    ):
        self.database_file = database_file or MARKET_DB_FILE
        self.min_market_cap_rp = float(min_market_cap_rp)
        self.fetcher = fetcher or _default_yahoo_fetcher
        self.fail_open = bool(fail_open)
        self._cache = {}
        self._last_attempt = {}
        self._load_cache_from_db()

    def _load_cache_from_db(self):
        try:
            initialize_market_database(self.database_file)
            conn = get_market_connection(self.database_file)
            try:
                rows_u = conn.execute(
                    "SELECT ticker, shares_outstanding FROM stock_universe WHERE shares_outstanding > 0"
                ).fetchall()
                for r in rows_u:
                    t = str(r["ticker"]).strip().upper()
                    self._cache[t] = {
                        "shares_outstanding": float(r["shares_outstanding"]),
                        "market_cap": None,
                    }

                rows_f = conn.execute(
                    """
                    SELECT f.ticker, f.market_cap
                    FROM daily_fundamental f
                    INNER JOIN (
                        SELECT ticker, MAX(date) AS max_date
                        FROM daily_fundamental
                        WHERE market_cap > 0
                        GROUP BY ticker
                    ) latest ON f.ticker = latest.ticker AND f.date = latest.max_date
                    """
                ).fetchall()
                for r in rows_f:
                    t = str(r["ticker"]).strip().upper()
                    entry = self._cache.setdefault(
                        t, {"shares_outstanding": None, "market_cap": None}
                    )
                    entry["market_cap"] = float(r["market_cap"])
            finally:
                conn.close()
        except Exception:
            pass

    def _persist_to_db(self, ticker, shares_outstanding, market_cap):
        try:
            if shares_outstanding is not None and shares_outstanding > 0:
                upsert_stock_universe(
                    [{"ticker": ticker, "shares_outstanding": shares_outstanding}],
                    database_file=self.database_file,
                )
            if market_cap is not None and market_cap > 0:
                today_str = datetime.now().strftime("%Y-%m-%d")
                upsert_daily_fundamental(
                    [{"ticker": ticker, "date": today_str, "market_cap": market_cap}],
                    database_file=self.database_file,
                )
        except Exception:
            pass

    def get_market_cap(self, ticker, last_price=0.0):
        clean_ticker = str(ticker or "").strip().upper()
        if not clean_ticker:
            return None

        entry = self._cache.get(clean_ticker)
        now_ts = time.monotonic()

        if entry is None:
            last_try = self._last_attempt.get(clean_ticker, 0.0)
            if now_ts - last_try >= RETRY_MISSING_SECONDS:
                self._last_attempt[clean_ticker] = now_ts
                try:
                    shares, mcap = self.fetcher(clean_ticker)
                except Exception:
                    shares, mcap = None, None
                if shares is not None or mcap is not None:
                    entry = {
                        "shares_outstanding": shares,
                        "market_cap": mcap,
                    }
                    self._cache[clean_ticker] = entry
                    self._persist_to_db(clean_ticker, shares, mcap)

        if not entry:
            return None

        shares = entry.get("shares_outstanding")
        if shares is not None and shares > 0 and last_price and float(last_price) > 0:
            return shares * float(last_price)

        return entry.get("market_cap")

    def passes(self, ticker, last_price=0.0):
        mcap = self.get_market_cap(ticker, last_price=last_price)
        if mcap is None:
            return self.fail_open
        return mcap >= self.min_market_cap_rp
