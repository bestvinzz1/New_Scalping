"""Cached EOD gainer rankings and daily volatility metrics."""

from datetime import datetime
import math

from core.market_db import MARKET_DB_FILE, get_market_connection, initialize_market_database


RANKING_PERIODS = (("A", 21), ("B", 63), ("C", 126))
TOP_GAINER_COUNT = 50


def calculate_top_gainer_codes(rows, top_n=TOP_GAINER_COUNT):
    """Rank positive 21/63/126-session returns and combine period tags."""
    history = {}
    for row in rows:
        ticker = str(row["ticker"]).strip().upper()
        close = row["close"]
        if ticker and close is not None and float(close) > 0:
            history.setdefault(ticker, []).append(float(close))

    returns = {}
    for ticker, closes in history.items():
        scores = {}
        for code, sessions in RANKING_PERIODS:
            if len(closes) > sessions and closes[0] > 0:
                score = (closes[0] / closes[sessions] - 1) * 100
                if math.isfinite(score):
                    scores[code] = score
        returns[ticker] = scores

    selected = {}
    for code, _ in RANKING_PERIODS:
        leaders = sorted(
            (
                (ticker, scores[code])
                for ticker, scores in returns.items()
                if scores.get(code, 0) > 0
            ),
            key=lambda item: (-item[1], item[0]),
        )[:top_n]
        for ticker, _ in leaders:
            selected.setdefault(ticker, []).append(code)

    return {
        ticker: {
            "universe_code": "".join(codes),
            "return_1m": returns[ticker].get("A"),
            "return_3m": returns[ticker].get("B"),
            "return_6m": returns[ticker].get("C"),
        }
        for ticker, codes in selected.items()
    }


def refresh_top_gainer_universe(database_file=MARKET_DB_FILE):
    """Load a persisted ranking for the latest EOD date or calculate it once."""
    initialize_market_database(database_file)
    connection = get_market_connection(database_file)
    try:
        latest = connection.execute(
            """SELECT MAX(date) AS source_date, MAX(created_at) AS source_updated_at
               FROM daily_technical WHERE close IS NOT NULL AND close > 0"""
        ).fetchone()
        source_date = latest["source_date"]
        source_updated_at = latest["source_updated_at"]
        if not source_date or not source_updated_at:
            return {}

        state = connection.execute(
            """SELECT source_date, source_updated_at
               FROM universe_rank_cache_state WHERE id=1"""
        ).fetchone()
        if (
            state
            and state["source_date"] == source_date
            and state["source_updated_at"] == source_updated_at
        ):
            cached = connection.execute(
                "SELECT ticker, universe_code FROM universe_rank_cache"
            ).fetchall()
            return {row["ticker"]: row["universe_code"] for row in cached}

        rows = connection.execute(
            """WITH ranked_history AS (
                   SELECT ticker, date, close,
                          ROW_NUMBER() OVER (
                              PARTITION BY ticker ORDER BY date DESC
                          ) AS session_rank
                   FROM daily_technical
                   WHERE date <= ? AND close IS NOT NULL AND close > 0
                     AND ticker IN (
                         SELECT ticker FROM daily_technical
                         WHERE date=? AND close IS NOT NULL AND close > 0
                     )
               )
               SELECT ticker, date, close
               FROM ranked_history
               WHERE session_rank <= 127
               ORDER BY ticker, session_rank""",
            (source_date, source_date),
        ).fetchall()
        rankings = calculate_top_gainer_codes(rows)
        computed_at = datetime.now().astimezone().isoformat(timespec="seconds")
        connection.execute("DELETE FROM universe_rank_cache")
        connection.executemany(
            """INSERT INTO universe_rank_cache (
                   ticker, source_date, source_updated_at, universe_code,
                   return_1m, return_3m, return_6m, computed_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    ticker,
                    source_date,
                    source_updated_at,
                    result["universe_code"],
                    result["return_1m"],
                    result["return_3m"],
                    result["return_6m"],
                    computed_at,
                )
                for ticker, result in rankings.items()
            ],
        )
        connection.execute(
            """INSERT INTO universe_rank_cache_state
                   (id, source_date, source_updated_at, computed_at)
               VALUES (1, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   source_date=excluded.source_date,
                   source_updated_at=excluded.source_updated_at,
                   computed_at=excluded.computed_at""",
            (source_date, source_updated_at, computed_at),
        )
        connection.execute(
            """UPDATE daily_technical SET universe_code=NULL
               WHERE date=?""",
            (source_date,),
        )
        connection.executemany(
            """UPDATE daily_technical SET universe_code=?
               WHERE ticker=? AND date=?""",
            [
                (result["universe_code"], ticker, source_date)
                for ticker, result in rankings.items()
            ],
        )
        connection.commit()
        return {
            ticker: result["universe_code"]
            for ticker, result in rankings.items()
        }
    finally:
        connection.close()


def load_latest_daily_metrics(database_file=MARKET_DB_FILE):
    """Return latest turnover, range, ATR(14)%, and MA8 Daily per ticker."""
    initialize_market_database(database_file)
    connection = get_market_connection(database_file)
    try:
        latest_date = connection.execute(
            """SELECT MAX(date) FROM daily_technical
               WHERE close IS NOT NULL AND close > 0"""
        ).fetchone()[0]
        if not latest_date:
            return {}, None
        rows = connection.execute(
            """WITH ranked_history AS (
                   SELECT ticker, date, open, high, low, close,
                          daily_value, value, ma8_daily,
                          ROW_NUMBER() OVER (
                              PARTITION BY ticker ORDER BY date DESC
                          ) AS session_rank
                   FROM daily_technical
                   WHERE date <= ? AND close IS NOT NULL AND close > 0
               )
               SELECT ticker, date, high, low, close, daily_value, value,
                      ma8_daily, session_rank
               FROM ranked_history
               WHERE session_rank <= 15
               ORDER BY ticker, session_rank""",
            (latest_date,),
        ).fetchall()
    finally:
        connection.close()

    by_ticker = {}
    for row in rows:
        by_ticker.setdefault(row["ticker"], []).append(row)

    metrics = {}
    ma8_backfills = []
    for ticker, history in by_ticker.items():
        latest = history[0]
        close = float(latest["close"])
        low = latest["low"]
        high = latest["high"]
        range_pct = (
            (float(high) - float(low)) / float(low) * 100
            if high is not None and low is not None and float(low) > 0
            else None
        )
        true_ranges = []
        for index, row in enumerate(history[:14]):
            row_high = row["high"]
            row_low = row["low"]
            if row_high is None or row_low is None or float(row_low) <= 0:
                continue
            true_range = float(row_high) - float(row_low)
            if index + 1 < len(history):
                previous_close = float(history[index + 1]["close"])
                true_range = max(
                    true_range,
                    abs(float(row_high) - previous_close),
                    abs(float(row_low) - previous_close),
                )
            true_ranges.append(true_range)
        atr14_pct = (
            sum(true_ranges) / len(true_ranges) / close * 100
            if len(true_ranges) == 14 and close > 0
            else None
        )
        ma8 = latest["ma8_daily"]
        if ma8 is None and len(history) >= 8:
            ma8 = sum(float(row["close"]) for row in history[:8]) / 8
            ma8_backfills.append((ma8, ticker, latest["date"]))
        metrics[ticker] = {
            "close": close,
            "daily_value": latest["daily_value"]
            if latest["daily_value"] is not None
            else latest["value"],
            "range_pct": range_pct,
            "atr14_pct": atr14_pct,
            "ma8_daily": ma8,
            "date": latest["date"],
        }
    if ma8_backfills:
        connection = get_market_connection(database_file)
        try:
            connection.executemany(
                """UPDATE daily_technical SET ma8_daily=?
                   WHERE ticker=? AND date=? AND ma8_daily IS NULL""",
                ma8_backfills,
            )
            connection.commit()
        finally:
            connection.close()
    return metrics, latest_date


def load_universe_snapshot(database_file=MARKET_DB_FILE):
    """Return cached A/B/C tags and the latest EOD filters in one snapshot."""
    universe_codes = refresh_top_gainer_universe(database_file)
    daily_metrics, source_date = load_latest_daily_metrics(database_file)
    return {
        "universe_codes": universe_codes,
        "daily_metrics": daily_metrics,
        "source_date": source_date,
    }
