"""Short-interval market data used by paper-trade trailing exits."""

import logging

import pandas as pd
import yfinance as yf
from curl_cffi.requests.exceptions import RequestException as CurlRequestException
from yfinance.exceptions import YFException


LOGGER = logging.getLogger(__name__)
BAR_INTERVAL = pd.Timedelta(minutes=5)
MAX_BAR_AGE = pd.Timedelta(minutes=20)


def latest_completed_ma8(frame, *, now=None):
    """Return the last completed 5-minute close and its rolling MA8."""
    if frame is None or frame.empty or "Close" not in frame:
        return None

    closes = pd.to_numeric(frame["Close"], errors="coerce").dropna()
    if closes.empty:
        return None

    bar_time = pd.Timestamp(closes.index[-1])
    current_time = pd.Timestamp(now) if now is not None else pd.Timestamp.now(
        tz=bar_time.tz
    )
    if bar_time.tz is None and current_time.tz is not None:
        current_time = current_time.tz_localize(None)
    elif bar_time.tz is not None and current_time.tz is None:
        current_time = current_time.tz_localize(bar_time.tz)
    elif bar_time.tz is not None:
        current_time = current_time.tz_convert(bar_time.tz)

    if bar_time + BAR_INTERVAL > current_time:
        closes = closes.iloc[:-1]
        if closes.empty:
            return None
        bar_time = pd.Timestamp(closes.index[-1])

    if current_time - (bar_time + BAR_INTERVAL) > MAX_BAR_AGE:
        return None

    average = closes.rolling(window=8, min_periods=8).mean().iloc[-1]
    if pd.isna(average):
        return None
    return {
        "close": float(closes.iloc[-1]),
        "ma8": float(average),
        "bar_time": bar_time.isoformat(),
    }


def load_5m_market_data(tickers):
    """Fetch completed Yahoo Finance 5-minute candles for IDX symbols."""
    results = {}
    errors = {}
    for ticker in sorted({str(item).strip().upper() for item in tickers if str(item).strip()}):
        try:
            frame = yf.Ticker(f"{ticker}.JK").history(
                period="1d",
                interval="5m",
                auto_adjust=False,
                prepost=False,
                timeout=10,
            )
        except (
            YFException,
            CurlRequestException,
            OSError,
            ValueError,
        ) as exc:
            LOGGER.warning("5-minute data unavailable for %s: %s", ticker, exc)
            errors[ticker] = str(exc)
            continue

        latest = latest_completed_ma8(frame)
        if latest is not None:
            results[ticker] = latest
    return results, errors
