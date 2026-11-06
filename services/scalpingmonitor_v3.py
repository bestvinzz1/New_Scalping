"""V3 ranking, scanner snapshot, and paper-trading logic."""

from bisect import bisect_left
from datetime import datetime
import json
import math
import sqlite3
import zlib
from pathlib import Path

from core.database import DATABASE_FILE as LIVE_DATABASE_FILE
from core.v3_database import (
    V3_DATABASE_FILE,
    get_v3_connection,
    initialize_v3_database,
)


MARKET_DATABASE_FILE = LIVE_DATABASE_FILE.parents[2] / "data" / "market_data.db"
HORIZONS = (("1d", 1, "A", 5), ("1w", 5, "B", 4), ("1m", 21, "C", 3),
            ("3m", 63, "D", 2), ("6m", 126, "E", 1))
INDEX_SYMBOLS = ("COMPOSITE", "^JKSE", "IHSG")
LOT_SIZE = 100
RISK_PERCENT = 0.3
MAX_PRICE_RISK_PERCENT = 3.0
MAX_ALLOCATION_PERCENT = 25.0
MAX_POSITIONS = 8
LIQUIDITY_MIN = 2_500_000_000
VOLATILITY_MIN = 5.0


def safe_number(value):
    try:
        if value is None or str(value).strip() == "":
            return None
        number = float(str(value).replace(",", "").strip())
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _column(row, *names):
    for name in names:
        if name in row:
            value = safe_number(row.get(name))
            if value is not None:
                return value
    return None


def idx_tick_size(price):
    value = safe_number(price)
    if value is None or value <= 0:
        return None
    if value < 200:
        return 1
    if value < 500:
        return 2
    if value < 2_000:
        return 5
    if value < 5_000:
        return 10
    return 25


def risk_reward_ratio(entry, stop, target):
    entry_value = safe_number(entry)
    stop_value = safe_number(stop)
    target_value = safe_number(target)
    if (
        entry_value is None
        or stop_value is None
        or target_value is None
        or entry_value <= 0
        or stop_value <= 0
        or stop_value >= entry_value
        or target_value <= entry_value
    ):
        return None
    return (target_value - entry_value) / (entry_value - stop_value)


def support_stop(support):
    support_value = safe_number(support)
    tick = idx_tick_size(support_value)
    return support_value - 2 * tick if tick and support_value > 2 * tick else None


def _rs_for_series(series, index, lookback):
    period = {1: "1d", 5: "1w", 21: "1m", 63: "3m", 126: "6m"}[lookback]
    source_roc = safe_number(series[index].get(f"roc{period}"))
    source_rs = safe_number(series[index].get(f"rs{period}"))
    if source_roc is not None and source_rs is not None:
        return source_roc, source_rs
    if index < lookback:
        return None, None
    close = safe_number(series[index].get("close"))
    prior = safe_number(series[index - lookback].get("close"))
    atr_percent = safe_number(series[index].get("atr14_pct"))
    if close is None or prior is None or prior <= 0 or atr_percent is None or atr_percent <= 0:
        return None, None
    roc = (close / prior - 1) * 100
    rs = roc / atr_percent
    if not math.isfinite(roc) or not math.isfinite(rs):
        return None, None
    return roc, rs


def _rank_scores(values):
    ordered = sorted(
        ((ticker, score) for ticker, score in values.items() if score is not None),
        key=lambda item: (-item[1], item[0]),
    )
    count = len(ordered)
    return {
        ticker: (rank, 100.0 if count <= 1 else (count - rank) / (count - 1) * 100)
        for rank, (ticker, _) in enumerate(ordered, start=1)
    }


def _metrics_at_date(series, index):
    row = series[index]
    volume_window = [
        _column(item, "volume", "v")
        for item in series[max(0, index - 19):index + 1]
    ]
    metrics = {
        "company_name": row.get("company_name"),
        "close": safe_number(row.get("close")),
        "atr14": safe_number(row.get("atr14")),
        "atr14_pct": safe_number(row.get("atr14_pct")),
        "daily_value": safe_number(row.get("daily_value", row.get("value"))),
        "average_daily_value_20d": None,
        "volume": safe_number(row.get("volume")),
        "daily_range_pct": safe_number(row.get("range_pct", row.get("daily_range_pct"))),
        "ma8": safe_number(row.get("ma8_daily", row.get("ma8"))),
        "ma13": safe_number(row.get("ma13")),
        "ma20": safe_number(row.get("ma20")),
        "ma55": safe_number(row.get("ma55")),
        "support1": safe_number(row.get("s1", row.get("support1"))),
        "resistance1": safe_number(row.get("r1", row.get("resistance1"))),
        "low52w": safe_number(row.get("low_52w", row.get("low52w"))),
        "ihsg_close": safe_number(row.get("ihsg_close")),
        "ihsg_atr14_pct": safe_number(row.get("ihsg_atr14_pct")),
        "ihsg_weighted_rs_score": safe_number(row.get("ihsg_weighted_rs_score")),
        **{
            f"ihsg_{field}{period}": safe_number(row.get(f"ihsg_{field}{period}"))
            for field in ("roc", "rs")
            for period, *_ in HORIZONS
        },
    }
    closes = [safe_number(item.get("close")) for item in series[max(0, index - 54):index + 1]]
    for window, key in ((8, "ma8"), (13, "ma13"), (20, "ma20"), (55, "ma55")):
        if metrics[key] is None and len(closes) >= window and all(value is not None for value in closes[-window:]):
            metrics[key] = sum(closes[-window:]) / window
    volume_ma20 = safe_number(row.get("vma20", row.get("volume_ma20")))
    if volume_ma20 is None and len(volume_window) == 20 and all(
        value is not None for value in volume_window
    ):
        volume_ma20 = sum(volume_window) / 20
    if metrics["ma20"] is not None and volume_ma20 is not None:
        metrics["average_daily_value_20d"] = metrics["ma20"] * volume_ma20
    if metrics["low52w"] is None:
        lows = [
            safe_number(item.get("low"))
            for item in series[max(0, index - 251):index + 1]
        ]
        valid_lows = [value for value in lows if value is not None and value > 0]
        metrics["low52w"] = min(valid_lows) if len(valid_lows) >= 252 else None
    support = metrics["support1"]
    fallback_used = support is None or support <= 0
    low52 = metrics["low52w"]
    if fallback_used:
        support = low52 if low52 is not None and low52 > 0 else None
        metrics["support1"] = support
        metrics["support_is_52w_low"] = support is not None
        metrics["support_source"] = "52W_LOW" if support is not None else None
    else:
        metrics["support_is_52w_low"] = bool(
            low52 is not None
            and math.isclose(support, low52, rel_tol=0.0, abs_tol=0.005)
        )
        metrics["support_source"] = row.get("support1_source") or (
            "52W_LOW" if metrics["support_is_52w_low"] else "FRACTAL"
        )
    if not fallback_used and row.get("support1_is_52w_low") is not None:
        metrics["support_is_52w_low"] = bool(row["support1_is_52w_low"])
    return metrics


def calculate_history_rankings(rows, *, index_symbol="COMPOSITE"):
    """Calculate all per-horizon and weighted ranks from confirmed EOD rows."""
    grouped = {}
    for source in rows:
        row = dict(source)
        ticker = str(row.get("ticker") or "").strip().upper()
        date = str(row.get("date") or "").strip()
        close = safe_number(row.get("close"))
        if not ticker or not date or close is None or close <= 0:
            continue
        row["ticker"] = ticker
        row["date"] = date
        grouped.setdefault(ticker, []).append(row)
    for series in grouped.values():
        series.sort(key=lambda item: item["date"])

    index = grouped.get(index_symbol.upper(), [])
    output = []
    evaluation_dates = sorted({row["date"] for ticker, series in grouped.items()
                               if ticker != index_symbol.upper() for row in series})
    for evaluation_date in evaluation_dates:
        index_date = next(
            (i for i in range(len(index) - 1, -1, -1) if index[i]["date"] == evaluation_date),
            None,
        )
        index_metrics = _metrics_at_date(index, index_date) if index_date is not None else None
        index_values = {}
        if index_metrics:
            index_values = {
                period: _rs_for_series(index, index_date, lookback)
                for period, lookback, _, _ in HORIZONS
            }
        index_rs = {
            period: values[1] for period, values in index_values.items()
        }
        index_complete = bool(index_rs) and all(value is not None for value in index_rs.values())
        index_weighted = (
            sum(index_rs[period] * weight for period, _, _, weight in HORIZONS) / 15
            if index_complete else None
        )

        per_ticker = {}
        horizon_scores = {period: {} for period, _, _, _ in HORIZONS}
        weighted_scores = {}
        for ticker, series in grouped.items():
            if ticker == index_symbol.upper():
                continue
            position = bisect_left([item["date"] for item in series], evaluation_date)
            if position >= len(series) or series[position]["date"] != evaluation_date:
                continue
            metrics = _metrics_at_date(series, position)
            row_values = {}
            for period, lookback, _, _ in HORIZONS:
                roc, rs = _rs_for_series(series, position, lookback)
                row_values[f"roc{period}"] = roc
                row_values[f"rs{period}"] = rs
                if rs is not None:
                    horizon_scores[period][ticker] = rs
            complete = all(row_values[f"rs{period}"] is not None for period, *_ in HORIZONS)
            weighted = (
                sum(row_values[f"rs{period}"] * weight for period, _, _, weight in HORIZONS) / 15
                if complete else None
            )
            if weighted is not None:
                weighted_scores[ticker] = weighted
            rs_difference = weighted - index_weighted if weighted is not None and index_weighted is not None else None
            per_ticker[ticker] = {
                **metrics,
                **row_values,
                "data_status": "COMPLETE" if complete else "INCOMPLETE",
                "weighted_rs_score": weighted,
                "ihsg_weighted_rs_score": index_weighted,
                "rs_difference": rs_difference,
                "rs_status": (
                    "OUTPERFORM" if rs_difference is not None and rs_difference > 0
                    else "UNDERPERFORM" if rs_difference is not None and rs_difference < 0
                    else "NEUTRAL" if rs_difference == 0 else "UNAVAILABLE"
                ),
            }

        ranks_by_horizon = {
            period: _rank_scores(scores)
            for period, scores in horizon_scores.items()
        }
        overall_ranks = _rank_scores(weighted_scores)
        universe_codes = {ticker: [] for ticker in per_ticker}
        for period, _, code, _ in HORIZONS:
            for ticker, _score in sorted(
                horizon_scores[period].items(), key=lambda item: (-item[1], item[0])
            )[:50]:
                universe_codes[ticker].append(code)

        for ticker, metric in per_ticker.items():
            metric["evaluation_date"] = evaluation_date
            metric["ticker"] = ticker
            metric["universe_code"] = "".join(universe_codes[ticker])
            for period, _, _, _ in HORIZONS:
                rank, percentile = ranks_by_horizon[period].get(ticker, (None, None))
                metric[f"rank{period}"] = rank
                metric[f"percentile{period}"] = percentile
            rank, percentile = overall_ranks.get(ticker, (None, None))
            metric["rs_rank"] = rank
            metric["rs_percentile"] = percentile
            output.append(metric)
    return output


def calculate_live_rankings(rows, evaluation_date):
    """Rank the full live scan using the RS columns emitted by the existing AFL scan."""
    technical_rows = []
    horizon_scores = {period: {} for period, *_ in HORIZONS}
    weighted_scores = {}
    for source in rows:
        ticker = str(source.get("Ticker") or source.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        metric = {
            "evaluation_date": evaluation_date,
            "ticker": ticker,
            "company_name": source.get("Company Name") or source.get("Name"),
            "close": _column(source, "Last Price", "Close", "close"),
            "volume": _column(source, "Volume", "volume"),
            "daily_value": _column(source, "Daily Value", "Value", "daily_value"),
            "average_daily_value_20d": _column(
                source, "Average Daily Value 20D", "Avg Daily Value 20D",
                "average_daily_value_20d",
            ),
            "daily_range_pct": _column(source, "Range %", "Daily Range%"),
            "atr14": _column(source, "ATR14", "ATR(14)"),
            "atr14_pct": _column(source, "ATR14 %", "ATR14%"),
            "ma8": _column(source, "MA8 Daily", "MA8"),
            "ma13": _column(source, "MA13 Daily", "MA13"),
            "ma20": _column(source, "MA20 Daily", "MA20"),
            "ma55": _column(source, "MA55 Daily", "MA55"),
            "support1": _column(source, "S1", "Support1", "Support 1"),
            "resistance1": _column(source, "R1", "Resistance1", "Resistance 1"),
            "low52w": _column(source, "52 Week Low", "52W Low"),
            "support_source": source.get("Support1 Source"),
            "support_is_52w_low": _column(source, "Support1 52W Low"),
            "ihsg_close": _column(source, "IHSG Close"),
            "ihsg_atr14_pct": _column(source, "IHSG ATR14 %"),
            "ihsg_weighted_rs_score": _column(
                source, "IHSG Weighted RS Score", "ihsg_weighted_rs_score"
            ),
        }
        if metric["support1"] is None or metric["support1"] <= 0:
            low52 = metric["low52w"]
            if low52 is not None and low52 > 0:
                metric["support1"] = low52
                metric["support_source"] = "52W_LOW"
                metric["support_is_52w_low"] = 1
        complete = True
        for period, _, _, _ in HORIZONS:
            metric[f"roc{period}"] = _column(source, f"ROC{period}")
            metric[f"rs{period}"] = _column(source, f"RS{period}")
            metric[f"ihsg_roc{period}"] = _column(source, f"IHSG ROC{period}")
            metric[f"ihsg_rs{period}"] = _column(source, f"IHSG RS{period}")
            value = metric[f"rs{period}"]
            if value is None:
                complete = False
            else:
                horizon_scores[period][ticker] = value
        supplied_weighted = _column(
            source, "Weighted RS Score", "Weighted RS", "weighted_rs_score"
        )
        metric["weighted_rs_score"] = supplied_weighted
        if complete and supplied_weighted is not None:
            weighted_scores[ticker] = supplied_weighted
        metric["data_status"] = "COMPLETE" if complete else "INCOMPLETE"
        technical_rows.append(metric)

    ranks_by_horizon = {
        period: _rank_scores(scores) for period, scores in horizon_scores.items()
    }
    overall_ranks = _rank_scores(weighted_scores)
    universe_codes = {row["ticker"]: [] for row in technical_rows}
    for period, _, code, _ in HORIZONS:
        top = sorted(
            horizon_scores[period].items(), key=lambda item: (-item[1], item[0])
        )[:50]
        for ticker, _score in top:
            universe_codes[ticker].append(code)

    output = []
    for metric in technical_rows:
        ticker = metric["ticker"]
        index_score = metric["ihsg_weighted_rs_score"]
        difference = (
            metric["weighted_rs_score"] - index_score
            if metric["weighted_rs_score"] is not None and index_score is not None
            else None
        )
        metric["rs_difference"] = difference
        metric["rs_status"] = (
            "OUTPERFORM" if difference is not None and difference > 0
            else "UNDERPERFORM" if difference is not None and difference < 0
            else "NEUTRAL" if difference == 0 else "UNAVAILABLE"
        )
        metric["universe_code"] = "".join(universe_codes[ticker])
        for period, _, _, _ in HORIZONS:
            rank, percentile = ranks_by_horizon[period].get(ticker, (None, None))
            metric[f"rank{period}"] = rank
            metric[f"percentile{period}"] = percentile
        metric["rs_rank"], metric["rs_percentile"] = overall_ranks.get(
            ticker, (None, None)
        )
        output.append(metric)
    return output


def persist_live_rankings(scan, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    scan_time = str(scan.get("scan_time") or "")
    try:
        evaluation_date = datetime.fromisoformat(scan_time).date().isoformat()
    except ValueError as error:
        raise ValueError("Live scan has an invalid scan_time.") from error
    rankings = calculate_live_rankings(scan.get("rows", []), evaluation_date)
    if not rankings:
        return {"evaluation_date": evaluation_date, "rows": 0, "complete": 0, "universe": 0}

    connection = get_v3_connection(database_file)
    try:
        with connection:
            connection.execute(
                "DELETE FROM sm_rs_ranking_history WHERE evaluation_date=?",
                (evaluation_date,),
            )
            connection.execute(
                "DELETE FROM sm_universe_history WHERE evaluation_date=?",
                (evaluation_date,),
            )
            connection.execute(
                "DELETE FROM sm_watchlist_history WHERE evaluation_date=?",
                (evaluation_date,),
            )
            connection.execute(
                "DELETE FROM sm_index_history WHERE evaluation_date=?",
                (evaluation_date,),
            )
            connection.execute(
                """DELETE FROM sm_technical_daily
                   WHERE evaluation_date=? AND source='AMIBROKER_LIVE'""",
                (evaluation_date,),
            )
            connection.executemany(
                """INSERT INTO sm_technical_daily (
                   ticker,evaluation_date,company_name,close,volume,daily_value,
                   average_daily_value_20d,
                   daily_range_pct,atr14,atr14_pct,ma8,ma13,ma20,ma55,
                   roc1d,roc1w,roc1m,roc3m,roc6m,rs1d,rs1w,rs1m,rs3m,rs6m,
                   support1,resistance1,low52w,support_source,support_is_52w_low,
                   ihsg_close,ihsg_atr14_pct,ihsg_roc1d,ihsg_roc1w,ihsg_roc1m,
                   ihsg_roc3m,ihsg_roc6m,ihsg_rs1d,ihsg_rs1w,ihsg_rs1m,
                   ihsg_rs3m,ihsg_rs6m,ihsg_weighted_rs_score,source,updated_at
                ) VALUES (
                   :ticker,:evaluation_date,:company_name,:close,:volume,:daily_value,
                   :average_daily_value_20d,
                   :daily_range_pct,:atr14,:atr14_pct,:ma8,:ma13,:ma20,:ma55,
                   :roc1d,:roc1w,:roc1m,:roc3m,:roc6m,:rs1d,:rs1w,:rs1m,:rs3m,:rs6m,
                   :support1,:resistance1,:low52w,:support_source,:support_is_52w_low,
                   :ihsg_close,:ihsg_atr14_pct,:ihsg_roc1d,:ihsg_roc1w,:ihsg_roc1m,
                   :ihsg_roc3m,:ihsg_roc6m,:ihsg_rs1d,:ihsg_rs1w,:ihsg_rs1m,
                   :ihsg_rs3m,:ihsg_rs6m,:ihsg_weighted_rs_score,
                   'AMIBROKER_LIVE',datetime('now')
                ) ON CONFLICT(ticker,evaluation_date) DO UPDATE SET
                   company_name=COALESCE(excluded.company_name,sm_technical_daily.company_name),
                   close=COALESCE(excluded.close,sm_technical_daily.close),
                   volume=COALESCE(excluded.volume,sm_technical_daily.volume),
                   daily_value=COALESCE(excluded.daily_value,sm_technical_daily.daily_value),
                   average_daily_value_20d=COALESCE(excluded.average_daily_value_20d,
                                                    sm_technical_daily.average_daily_value_20d),
                   daily_range_pct=COALESCE(excluded.daily_range_pct,sm_technical_daily.daily_range_pct),
                   atr14=COALESCE(excluded.atr14,sm_technical_daily.atr14),
                   atr14_pct=COALESCE(excluded.atr14_pct,sm_technical_daily.atr14_pct),
                   ma8=COALESCE(excluded.ma8,sm_technical_daily.ma8),
                   ma13=COALESCE(excluded.ma13,sm_technical_daily.ma13),
                   ma20=COALESCE(excluded.ma20,sm_technical_daily.ma20),
                   ma55=COALESCE(excluded.ma55,sm_technical_daily.ma55),
                   roc1d=excluded.roc1d,roc1w=excluded.roc1w,roc1m=excluded.roc1m,
                   roc3m=excluded.roc3m,roc6m=excluded.roc6m,
                   rs1d=excluded.rs1d,rs1w=excluded.rs1w,rs1m=excluded.rs1m,
                   rs3m=excluded.rs3m,rs6m=excluded.rs6m,
                   support1=COALESCE(excluded.support1,sm_technical_daily.support1),
                   resistance1=COALESCE(excluded.resistance1,sm_technical_daily.resistance1),
                   low52w=COALESCE(excluded.low52w,sm_technical_daily.low52w),
                   support_source=COALESCE(excluded.support_source,sm_technical_daily.support_source),
                   support_is_52w_low=COALESCE(excluded.support_is_52w_low,
                                               sm_technical_daily.support_is_52w_low),
                   ihsg_close=excluded.ihsg_close,ihsg_atr14_pct=excluded.ihsg_atr14_pct,
                   ihsg_roc1d=excluded.ihsg_roc1d,ihsg_roc1w=excluded.ihsg_roc1w,
                   ihsg_roc1m=excluded.ihsg_roc1m,ihsg_roc3m=excluded.ihsg_roc3m,
                   ihsg_roc6m=excluded.ihsg_roc6m,ihsg_rs1d=excluded.ihsg_rs1d,
                   ihsg_rs1w=excluded.ihsg_rs1w,ihsg_rs1m=excluded.ihsg_rs1m,
                   ihsg_rs3m=excluded.ihsg_rs3m,ihsg_rs6m=excluded.ihsg_rs6m,
                   ihsg_weighted_rs_score=excluded.ihsg_weighted_rs_score,
                   source=excluded.source,updated_at=excluded.updated_at""",
                rankings,
            )
            connection.executemany(
                """INSERT INTO sm_rs_ranking_history (
                   evaluation_date,ticker,data_status,roc1d,roc1w,roc1m,roc3m,roc6m,
                   rs1d,rs1w,rs1m,rs3m,rs6m,rank1d,rank1w,rank1m,rank3m,rank6m,
                   weighted_rs_score,rs_rank,rs_percentile,ihsg_weighted_rs_score,
                   rs_difference,rs_status
                ) VALUES (
                   :evaluation_date,:ticker,:data_status,:roc1d,:roc1w,:roc1m,:roc3m,:roc6m,
                   :rs1d,:rs1w,:rs1m,:rs3m,:rs6m,:rank1d,:rank1w,:rank1m,:rank3m,:rank6m,
                   :weighted_rs_score,:rs_rank,:rs_percentile,:ihsg_weighted_rs_score,
                   :rs_difference,:rs_status
                )""",
                rankings,
            )
            for row in rankings:
                if row["universe_code"]:
                    connection.execute(
                        "INSERT INTO sm_universe_history VALUES (?,?,?)",
                        (evaluation_date,row["ticker"],row["universe_code"]),
                    )
                    connection.execute(
                        "INSERT INTO sm_watchlist_history VALUES (?,?,?,?,?)",
                        (
                            evaluation_date,row["ticker"],row["rs_rank"],
                            row["weighted_rs_score"],row["universe_code"],
                        ),
                    )

            first = rankings[0]
            index_values = {
                period: first[f"ihsg_rs{period}"] for period, *_ in HORIZONS
            }
            index_complete = all(value is not None for value in index_values.values())
            connection.execute(
                """INSERT INTO sm_index_history (
                   evaluation_date,index_symbol,close,atr14_pct,
                   roc1d,roc1w,roc1m,roc3m,roc6m,rs1d,rs1w,rs1m,rs3m,rs6m,
                   weighted_rs_score,data_status
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    evaluation_date,"COMPOSITE",first["ihsg_close"],
                    first["ihsg_atr14_pct"],
                    first["ihsg_roc1d"],first["ihsg_roc1w"],first["ihsg_roc1m"],
                    first["ihsg_roc3m"],first["ihsg_roc6m"],
                    first["ihsg_rs1d"],first["ihsg_rs1w"],first["ihsg_rs1m"],
                    first["ihsg_rs3m"],first["ihsg_rs6m"],
                    first["ihsg_weighted_rs_score"],
                    "COMPLETE" if index_complete else "INCOMPLETE",
                ),
            )
    finally:
        connection.close()

    return {
        "evaluation_date": evaluation_date,
        "rows": len(rankings),
        "complete": sum(row["data_status"] == "COMPLETE" for row in rankings),
        "universe": sum(bool(row["universe_code"]) for row in rankings),
    }


def load_eod_history(database_file=MARKET_DATABASE_FILE, target_database=V3_DATABASE_FILE):
    path = Path(database_file).resolve().as_posix()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """SELECT d.ticker, d.date, d.open, d.high, d.low, d.close, d.volume,
                      COALESCE(d.daily_value, d.value) AS daily_value, d.value,
                      d.range_pct, d.atr14, d.atr14_pct, d.ma8_daily, d.ma20,
                      d.ma50, d.s1, d.r1, d.low_52w, u.company_name
               FROM daily_technical d
               LEFT JOIN stock_universe u ON u.ticker=d.ticker
               WHERE d.close IS NOT NULL AND d.close > 0
               ORDER BY d.ticker, d.date"""
        ).fetchall()
        output = [dict(row) for row in rows]
    finally:
        connection.close()
    target_path = Path(target_database).resolve().as_posix()
    if target_database and Path(target_database).exists():
        extra = sqlite3.connect(
            f"file:{target_path}?mode=ro", uri=True, timeout=10
        )
        extra.row_factory = sqlite3.Row
        try:
            extended = extra.execute(
                """SELECT * FROM sm_technical_daily
                   WHERE source='AMIBROKER_EOD'"""
            ).fetchall()
        finally:
            extra.close()
        by_key = {(row["ticker"], row["date"]): row for row in output}
        for stored in extended:
            item = dict(stored)
            key = (item["ticker"], item["evaluation_date"])
            base = by_key.setdefault(key, {"ticker": key[0], "date": key[1]})
            for field, value in item.items():
                if field not in ("ticker", "evaluation_date", "source", "updated_at") and value is not None:
                    base[field] = value
        output = list(by_key.values())

    benchmarks = {}
    for row in output:
        if safe_number(row.get("ihsg_weighted_rs_score")) is None:
            continue
        date = str(row.get("date") or row.get("evaluation_date") or "")
        benchmarks.setdefault(date, row)
    for date, row in benchmarks.items():
        output.append({
            "ticker": "COMPOSITE",
            "date": date,
            "close": row.get("ihsg_close"),
            "atr14_pct": row.get("ihsg_atr14_pct"),
            **{
                f"{field}{period}": row.get(f"ihsg_{field}{period}")
                for field in ("roc", "rs")
                for period, *_ in HORIZONS
            },
            "weighted_rs_score": row.get("ihsg_weighted_rs_score"),
        })
    return output


def upsert_v3_eod_observations(rows, database_file=V3_DATABASE_FILE):
    """Persist AmiBroker EOD rows in the isolated V3 database."""
    initialize_v3_database(database_file)
    if not rows:
        return 0
    columns = [
        "ticker", "evaluation_date", "close", "volume", "daily_value",
        "average_daily_value_20d",
        "daily_range_pct", "atr14", "atr14_pct", "ma8", "ma13", "ma20", "ma55",
        "roc1d", "roc1w", "roc1m", "roc3m", "roc6m",
        "rs1d", "rs1w", "rs1m", "rs3m", "rs6m",
        "support1", "resistance1", "low52w", "support_source",
        "support_is_52w_low", "ihsg_close", "ihsg_atr14_pct",
        "ihsg_roc1d", "ihsg_roc1w", "ihsg_roc1m", "ihsg_roc3m", "ihsg_roc6m",
        "ihsg_rs1d", "ihsg_rs1w", "ihsg_rs1m", "ihsg_rs3m", "ihsg_rs6m",
        "ihsg_weighted_rs_score",
    ]
    source_keys = {
        "ticker": "ticker", "evaluation_date": "date", "close": "close",
        "volume": "volume", "daily_value": "daily_value", "daily_range_pct": "range_pct",
        "average_daily_value_20d": "average_daily_value_20d",
        "atr14": "atr14", "atr14_pct": "atr14_pct", "ma8": "ma8_daily",
        "ma13": "ma13", "ma20": "ma20", "ma55": "ma55",
        "support1": "s1", "resistance1": "r1", "low52w": "low_52w",
        "support_source": "support1_source",
        "support_is_52w_low": "support1_is_52w_low",
    }
    source_keys.update({
        f"roc{period}": f"roc{period}" for period, *_ in HORIZONS
    })
    source_keys.update({
        f"rs{period}": f"rs{period}" for period, *_ in HORIZONS
    })
    source_keys.update({
        "ihsg_close": "ihsg_close", "ihsg_atr14_pct": "ihsg_atr14_pct",
        "ihsg_weighted_rs_score": "ihsg_weighted_rs_score",
        **{
            f"ihsg_{field}{period}": f"ihsg_{field}{period}"
            for field in ("roc", "rs") for period, *_ in HORIZONS
        },
    })
    placeholders = ",".join("?" for _ in columns)
    assignments = ",".join(
        f"{column}=COALESCE(excluded.{column},sm_technical_daily.{column})"
        for column in columns[2:]
    )
    sql = f"""INSERT INTO sm_technical_daily (
        {','.join(columns)},source,updated_at
    ) VALUES ({placeholders},'AMIBROKER_EOD',datetime('now'))
    ON CONFLICT(ticker,evaluation_date) DO UPDATE SET
        {assignments},source='AMIBROKER_EOD',updated_at=datetime('now')"""
    payload = []
    for row in rows:
        ticker = str(row.get("ticker") or "").strip().upper()
        date = str(row.get("date") or "").strip()
        if not ticker or not date:
            continue
        payload.append(tuple(
            ticker if key == "ticker"
            else date if key == "evaluation_date"
            else row.get(source_keys.get(key, key))
            for key in columns
        ))
    connection = get_v3_connection(database_file)
    try:
        with connection:
            connection.executemany(sql, payload)
        return len(payload)
    finally:
        connection.close()


def refresh_eod_rankings(
    source_database=MARKET_DATABASE_FILE,
    target_database=V3_DATABASE_FILE,
    *,
    index_symbol="COMPOSITE",
):
    initialize_v3_database(target_database)
    source_rows = load_eod_history(source_database, target_database)
    rankings = calculate_history_rankings(source_rows, index_symbol=index_symbol)
    if not rankings:
        return {"evaluation_date": None, "rows": 0, "complete": 0, "universe": 0}
    latest_date = max(row["evaluation_date"] for row in rankings)
    newest = [row for row in rankings if row["evaluation_date"] == latest_date]
    grouped = {}
    for row in source_rows:
        grouped.setdefault(str(row["ticker"]).upper(), []).append(row)
    index_series = sorted(grouped.get(index_symbol.upper(), []), key=lambda row: row["date"])
    rankings_by_date = {}
    for row in rankings:
        rankings_by_date.setdefault(row["evaluation_date"], []).append(row)
    connection = get_v3_connection(target_database)
    try:
        with connection:
            connection.executemany(
                """INSERT INTO sm_technical_daily (
                    ticker,evaluation_date,company_name,close,volume,daily_value,
                    daily_range_pct,atr14,atr14_pct,ma8,ma13,ma20,ma55,
                    roc1d,roc1w,roc1m,roc3m,roc6m,rs1d,rs1w,rs1m,rs3m,rs6m,
                    support1,resistance1,low52w,support_source,support_is_52w_low,
                    source,updated_at
                ) VALUES (
                    :ticker,:evaluation_date,:company_name,:close,:volume,:daily_value,
                    :daily_range_pct,:atr14,:atr14_pct,:ma8,:ma13,:ma20,:ma55,
                    :roc1d,:roc1w,:roc1m,:roc3m,:roc6m,:rs1d,:rs1w,:rs1m,:rs3m,:rs6m,
                    :support1,:resistance1,:low52w,:support_source,:support_is_52w_low,
                    'AMIBROKER_EOD',datetime('now')
                ) ON CONFLICT(ticker,evaluation_date) DO UPDATE SET
                    company_name=excluded.company_name,close=excluded.close,
                    volume=excluded.volume,daily_value=excluded.daily_value,
                    daily_range_pct=excluded.daily_range_pct,atr14=excluded.atr14,
                    atr14_pct=excluded.atr14_pct,ma8=excluded.ma8,ma13=excluded.ma13,
                    ma20=excluded.ma20,ma55=excluded.ma55,roc1d=excluded.roc1d,
                    roc1w=excluded.roc1w,roc1m=excluded.roc1m,roc3m=excluded.roc3m,
                    roc6m=excluded.roc6m,rs1d=excluded.rs1d,rs1w=excluded.rs1w,
                    rs1m=excluded.rs1m,rs3m=excluded.rs3m,rs6m=excluded.rs6m,
                    support1=excluded.support1,resistance1=excluded.resistance1,
                    low52w=excluded.low52w,support_source=excluded.support_source,
                    support_is_52w_low=excluded.support_is_52w_low,
                    updated_at=excluded.updated_at""",
                rankings,
            )
            for row in rankings:
                connection.execute(
                    """INSERT INTO sm_rs_ranking_history (
                        evaluation_date,ticker,data_status,roc1d,roc1w,roc1m,roc3m,roc6m,
                        rs1d,rs1w,rs1m,rs3m,rs6m,rank1d,rank1w,rank1m,rank3m,rank6m,
                        weighted_rs_score,rs_rank,rs_percentile,ihsg_weighted_rs_score,
                        rs_difference,rs_status
                    ) VALUES (
                        :evaluation_date,:ticker,:data_status,:roc1d,:roc1w,:roc1m,:roc3m,:roc6m,
                        :rs1d,:rs1w,:rs1m,:rs3m,:rs6m,:rank1d,:rank1w,:rank1m,:rank3m,:rank6m,
                        :weighted_rs_score,:rs_rank,:rs_percentile,:ihsg_weighted_rs_score,
                        :rs_difference,:rs_status
                    ) ON CONFLICT(evaluation_date,ticker) DO UPDATE SET
                       data_status=excluded.data_status,roc1d=excluded.roc1d,
                       roc1w=excluded.roc1w,roc1m=excluded.roc1m,roc3m=excluded.roc3m,
                       roc6m=excluded.roc6m,rs1d=excluded.rs1d,rs1w=excluded.rs1w,
                       rs1m=excluded.rs1m,rs3m=excluded.rs3m,rs6m=excluded.rs6m,
                       rank1d=excluded.rank1d,rank1w=excluded.rank1w,rank1m=excluded.rank1m,
                       rank3m=excluded.rank3m,rank6m=excluded.rank6m,
                       weighted_rs_score=excluded.weighted_rs_score,rs_rank=excluded.rs_rank,
                       rs_percentile=excluded.rs_percentile,
                       ihsg_weighted_rs_score=excluded.ihsg_weighted_rs_score,
                       rs_difference=excluded.rs_difference,rs_status=excluded.rs_status""",
                    row,
                )
                if row["universe_code"]:
                    connection.execute(
                        """INSERT INTO sm_universe_history VALUES (?,?,?)
                           ON CONFLICT(evaluation_date,ticker) DO UPDATE SET
                           universe_code=excluded.universe_code""",
                        (row["evaluation_date"], row["ticker"], row["universe_code"]),
                    )
                    connection.execute(
                        """INSERT INTO sm_watchlist_history
                           VALUES (?,?,?,?,?)
                           ON CONFLICT(evaluation_date,ticker) DO UPDATE SET
                           overall_rank=excluded.overall_rank,
                           weighted_rs_score=excluded.weighted_rs_score,
                           universe_code=excluded.universe_code""",
                        (row["evaluation_date"], row["ticker"], row["rs_rank"],
                         row["weighted_rs_score"], row["universe_code"]),
                    )
            if index_series:
                for idx, index_row in enumerate(index_series):
                    eval_date = index_row["date"]
                    if eval_date not in rankings_by_date:
                        continue
                    index_metric = _metrics_at_date(index_series, idx)
                    index_values = {
                        period: _rs_for_series(index_series, idx, lookback)
                        for period, lookback, _, _ in HORIZONS
                    }
                    index_weighted = (
                        sum(index_values[p][1] * weight for p, _, _, weight in HORIZONS) / 15
                        if all(pair[1] is not None for pair in index_values.values())
                        else None
                    )
                    connection.execute(
                        """INSERT INTO sm_index_history (
                           evaluation_date,index_symbol,close,atr14_pct,
                           roc1d,roc1w,roc1m,roc3m,roc6m,
                           rs1d,rs1w,rs1m,rs3m,rs6m,weighted_rs_score,data_status
                           ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(evaluation_date,index_symbol) DO UPDATE SET
                           close=excluded.close,atr14_pct=excluded.atr14_pct,
                           roc1d=excluded.roc1d,roc1w=excluded.roc1w,roc1m=excluded.roc1m,
                           roc3m=excluded.roc3m,roc6m=excluded.roc6m,
                           rs1d=excluded.rs1d,rs1w=excluded.rs1w,rs1m=excluded.rs1m,
                           rs3m=excluded.rs3m,rs6m=excluded.rs6m,
                           weighted_rs_score=excluded.weighted_rs_score,
                           data_status=excluded.data_status""",
                        (eval_date,index_symbol,index_metric["close"],index_metric["atr14_pct"],
                         *(index_values[p][0] for p, *_ in HORIZONS),
                         *(index_values[p][1] for p, *_ in HORIZONS),
                         index_weighted,"COMPLETE" if index_weighted is not None else "INCOMPLETE"),
                    )
        return {
            "evaluation_date": latest_date,
            "rows": len(newest),
            "complete": sum(row["data_status"] == "COMPLETE" for row in newest),
            "universe": sum(bool(row["universe_code"]) for row in newest),
        }
    finally:
        connection.close()


def read_latest_live_snapshot(database_file=LIVE_DATABASE_FILE):
    path = Path(database_file).resolve().as_posix()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    try:
        meta = connection.execute(
            "SELECT id,scan_time FROM scan_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not meta:
            return None
        records = connection.execute(
            """SELECT ticker,row_json FROM scan_observations
               WHERE scan_id=? AND is_today=1 ORDER BY ticker""",
            (meta[0],),
        ).fetchall()
    finally:
        connection.close()
    rows = []
    for ticker, payload in records:
        try:
            text = zlib.decompress(payload).decode("utf-8") if isinstance(payload, bytes) else payload
            row = json.loads(text)
        except (TypeError, ValueError, zlib.error, UnicodeDecodeError):
            continue
        if not isinstance(row, dict):
            continue
        row["Ticker"] = str(ticker).strip().upper()
        rows.append(row)
    return {"scan_id": meta[0], "scan_time": meta[1], "rows": rows}


def load_latest_rankings(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        return [
            dict(row)
            for row in connection.execute(
                """SELECT r.*,u.universe_code,t.company_name,t.ma8,t.ma13,t.ma20,t.ma55,
                          t.close,t.daily_value,t.average_daily_value_20d,t.volume,
                          t.daily_range_pct,t.atr14_pct,
                          t.support1,t.resistance1,t.low52w,t.support_source,
                          t.support_is_52w_low
                   FROM sm_rs_ranking_history r
                   LEFT JOIN sm_universe_history u
                     ON u.evaluation_date=r.evaluation_date AND u.ticker=r.ticker
                   LEFT JOIN sm_technical_daily t
                     ON t.evaluation_date=r.evaluation_date AND t.ticker=r.ticker
                   WHERE r.evaluation_date=(SELECT MAX(evaluation_date)
                                            FROM sm_rs_ranking_history)
                   ORDER BY r.rs_rank IS NULL,r.rs_rank,r.ticker""").fetchall()
        ]
    finally:
        connection.close()


def build_candidates(live_rows, rankings, settings):
    rank_by_ticker = {
        row["ticker"]: row for row in rankings
        if row.get("universe_code") and row.get("data_status") == "COMPLETE"
    }
    capital = safe_number(settings.get("capital")) or 100_000_000
    risk_pct = min(safe_number(settings.get("risk_pct")) or RISK_PERCENT, RISK_PERCENT)
    allocation_pct = min(safe_number(settings.get("allocation_pct")) or MAX_ALLOCATION_PERCENT,
                         MAX_ALLOCATION_PERCENT)
    open_positions = settings.get("open_positions", [])
    open_tickers = {row["ticker"] for row in open_positions}
    position_limit = safe_number(settings.get("max_positions")) or MAX_POSITIONS
    has_position_capacity = len(open_positions) < position_limit
    allocated = sum(safe_number(row.get("allocation_value")) or 0 for row in open_positions)
    available_capital = max(0.0, capital - allocated)
    buy_fee = safe_number(settings.get("buy_fee_pct")) or 0
    sell_fee = safe_number(settings.get("sell_fee_pct")) or 0
    output = []
    for row in live_rows:
        ticker = str(row.get("Ticker") or row.get("ticker") or "").strip().upper()
        rank = rank_by_ticker.get(ticker)
        if not rank:
            continue
        price = _column(row, "Last Price", "Close", "close")
        support = _column(row, "S1", "Support1", "support1")
        support_fallback_used = support is None or support <= 0
        if support_fallback_used:
            support = _column(row, "52 Week Low", "52W Low")
            if support is None:
                support = safe_number(rank.get("low52w"))
        if support is None or support <= 0:
            support = safe_number(rank.get("support1"))
        resistance = _column(row, "R1", "Resistance1", "resistance1")
        if resistance is None:
            resistance = safe_number(rank.get("resistance1"))
        daily_value = _column(row, "Daily Value", "Value", "Value (Rp)", "daily_value")
        if daily_value is None:
            bio = _column(row, "Value (Bio)")
            daily_value = bio * 1_000_000_000 if bio is not None else rank.get("daily_value")
        range_pct = _column(row, "Range %", "Daily Range%")
        atr_pct = _column(row, "ATR14 %", "ATR14%", "Volatility ATR %")
        if atr_pct is None:
            atr_pct = rank.get("atr14_pct")
        low52 = _column(row, "52 Week Low", "52W Low")
        if low52 is None:
            low52 = safe_number(rank.get("low52w"))
        support_low_flag = _column(row, "Support1 52W Low")
        support_source = str(
            row.get("Support1 Source") or rank.get("support_source") or ""
        ).upper()
        if support_fallback_used and support is not None and support > 0:
            support_low_flag = 1
            support_source = "52W_LOW"
        elif support_low_flag is None and "52W_LOW" in support_source:
            support_low_flag = 1
        elif support_low_flag is None and "FRACTAL" in support_source:
            support_low_flag = 0
        if low52 is None and support_low_flag is None:
            continue
        stop = support_stop(support)
        distance = (price - support) / price * 100 if price and support and price > 0 else None
        upside = (resistance - price) / price * 100 if price and resistance and price > 0 else None
        risk = (price - stop) / price * 100 if price and stop and price > 0 else None
        support_is_52w = (
            bool(support_low_flag)
            if support_low_flag is not None
            else bool(
                support is not None and low52 is not None
                and math.isclose(support, low52, rel_tol=0.0, abs_tol=0.005)
            )
        )
        volatility_min = safe_number(settings.get("volatility_min"))
        if volatility_min is None:
            volatility_min = VOLATILITY_MIN
        liquidity_min = safe_number(settings.get("liquidity_min"))
        if liquidity_min is None:
            liquidity_min = LIQUIDITY_MIN
        volatility_ok = any(value is not None and value > volatility_min for value in (range_pct, atr_pct))
        eligible = (
            distance is not None and 0 <= distance <= 3
            and upside is not None and upside >= 25
            and daily_value is not None and daily_value >= liquidity_min
            and volatility_ok
            and risk is not None and risk <= MAX_PRICE_RISK_PERCENT
            and stop is not None and stop > 0
            and ticker not in open_tickers
            and has_position_capacity
        )
        risk_amount = capital * risk_pct / 100
        risk_per_share_after_fees = (
            price - stop
            + price * buy_fee / 100
            + stop * sell_fee / 100
        ) if price is not None and stop is not None else None
        risk_lots = (
            math.floor(risk_amount / (risk_per_share_after_fees * LOT_SIZE))
            if eligible and risk_per_share_after_fees and risk_per_share_after_fees > 0 else 0
        )
        allocation_lots = math.floor(capital * allocation_pct / 100 / (price * LOT_SIZE)) if eligible else 0
        cash_lots = math.floor(available_capital / (price * LOT_SIZE * (1 + buy_fee / 100))) if eligible and price else 0
        lots = max(0, min(risk_lots, allocation_lots, cash_lots))
        output.append({
            **rank,
            **row,
            "ticker": ticker,
            "entry_price": price,
            "support1": support,
            "resistance1": resistance,
            "initial_sl": stop,
            "distance_to_support_pct": distance,
            "resistance_upside_pct": upside,
            "risk_pct": risk,
            "risk_reward_ratio": risk_reward_ratio(price, support, resistance),
            "risk_amount": risk_amount,
            "daily_value": daily_value,
            "range_pct": range_pct,
            "atr14_pct": atr_pct,
            "recommended_lots": lots,
            "position_value": lots * LOT_SIZE * price if price else 0,
            "eligible": eligible,
            "support_is_52w_low": support_is_52w,
            "already_open": ticker in open_tickers,
            "signal_reason": (
                f"Entry dekat S1 ({distance:.2f}%), upside R1 {upside:.2f}%"
                if distance is not None and upside is not None
                else "Data harga/support/resistance tidak lengkap."
            ),
        })
    def candidate_order(item):
        rank = safe_number(item.get("rs_rank"))
        return (
            not item["eligible"],
            rank if rank is not None else math.inf,
            item["ticker"],
        )

    return sorted(output, key=candidate_order)


def create_signal_alerts(scan, candidates, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    count = 0
    connection = get_v3_connection(database_file)
    try:
        with connection:
            eligible_tickers = [
                candidate["ticker"] for candidate in candidates if candidate.get("eligible")
            ]
            if eligible_tickers:
                placeholders = ",".join("?" for _ in eligible_tickers)
                connection.execute(
                    f"""UPDATE sm_trading_signals SET status='EXPIRED'
                        WHERE status='ACTIVE' AND ticker NOT IN ({placeholders})""",
                    eligible_tickers,
                )
            else:
                connection.execute(
                    "UPDATE sm_trading_signals SET status='EXPIRED' WHERE status='ACTIVE'"
                )
            for candidate in candidates:
                if not candidate.get("eligible"):
                    continue
                date = str(scan["scan_time"])[:10]
                code = candidate["universe_code"]
                key = f"{date}:{candidate['ticker']}:{code}"
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO sm_trading_signals
                       (signal_key,ticker,signal_time,scan_id,status,row_json)
                       VALUES (?,?,?,?,?,?)""",
                    (key,candidate["ticker"],scan["scan_time"],scan["scan_id"],"ACTIVE",
                     json.dumps(candidate, default=str)),
                )
                count += cursor.rowcount
    finally:
        connection.close()
    return count


def load_active_signals(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        signals = []
        for row in connection.execute(
            "SELECT * FROM sm_trading_signals WHERE status='ACTIVE' ORDER BY signal_time DESC"
        ):
            signal = dict(row)
            candidate = json.loads(signal.pop("row_json"))
            signal.update({
                "entry_price": candidate.get("entry_price"),
                "reason": candidate.get("signal_reason"),
                "universe_code": candidate.get("universe_code"),
            })
            signals.append(signal)
        return signals
    finally:
        connection.close()


def cancel_signal(signal_id, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE sm_trading_signals SET status='CANCELLED' WHERE id=? AND status='ACTIVE'",
                (int(signal_id),),
            )
        return cursor.rowcount == 1
    finally:
        connection.close()


def persist_live_snapshot(scan, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        with connection:
            connection.execute("DELETE FROM sm_live_snapshot")
            connection.executemany(
                """INSERT INTO sm_live_snapshot
                   (ticker,scan_id,scan_time,last_price,row_json) VALUES (?,?,?,?,?)""",
                [
                    (
                        row["Ticker"],scan["scan_id"],scan["scan_time"],
                        _column(row,"Last Price","Close"),
                        json.dumps(row,ensure_ascii=False,default=str),
                    )
                    for row in scan["rows"]
                    if row.get("Ticker")
                ],
            )
            connection.execute(
                """INSERT INTO sm_scanner_status (
                   id,observer_status,last_scan_id,last_scan_time,last_success_time,
                   last_error,scan_interval_seconds,rows_scanned,updated_at
                   ) VALUES (1,'RUNNING',?,?,?,NULL,2,?,datetime('now'))
                   ON CONFLICT(id) DO UPDATE SET
                     last_scan_id=excluded.last_scan_id,
                     last_scan_time=excluded.last_scan_time,
                     last_success_time=excluded.last_success_time,
                     last_error=NULL,rows_scanned=excluded.rows_scanned,
                     updated_at=excluded.updated_at""",
                (scan["scan_id"],scan["scan_time"],datetime.now().astimezone().isoformat(),
                 len(scan["rows"])),
            )
    finally:
        connection.close()


def load_open_positions(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM sm_positions WHERE status IN ('OPEN','PARTIAL_TP','BREAK_EVEN','TRAILING') ORDER BY entry_time"
        )]
    finally:
        connection.close()


def simulate_buy(candidate, settings, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    if not candidate.get("eligible"):
        raise ValueError("Saham tidak memenuhi seluruh persyaratan BUY.")
    connection = get_v3_connection(database_file)
    try:
        connection.execute("BEGIN IMMEDIATE")
        open_rows = connection.execute(
            """SELECT ticker,allocation_value FROM sm_positions
               WHERE status IN ('OPEN','PARTIAL_TP','BREAK_EVEN','TRAILING')"""
        ).fetchall()
        if len(open_rows) >= min(int(settings.get("max_positions", MAX_POSITIONS)), MAX_POSITIONS):
            raise ValueError("Batas posisi aktif sudah tercapai.")
        if any(row["ticker"] == candidate["ticker"] for row in open_rows):
            raise ValueError("Posisi untuk ticker ini sudah terbuka.")
        capital = safe_number(settings.get("capital")) or 100_000_000
        allocated = sum(row["allocation_value"] for row in open_rows)
        available = max(0, capital - allocated)
        entry = safe_number(candidate.get("entry_price"))
        stop = safe_number(candidate.get("initial_sl"))
        risk_pct = min(safe_number(settings.get("risk_pct")) or RISK_PERCENT, RISK_PERCENT)
        risk_amount = capital * risk_pct / 100
        buy_fee_pct = safe_number(settings.get("buy_fee_pct")) or 0
        sell_fee_pct = safe_number(settings.get("sell_fee_pct")) or 0
        risk_per_share = (
            entry-stop+entry*buy_fee_pct/100+stop*sell_fee_pct/100
            if entry and stop and entry > stop else None
        )
        risk_lots = math.floor(risk_amount / (risk_per_share * LOT_SIZE)) if risk_per_share else 0
        allocation_pct = min(
            safe_number(settings.get("allocation_pct")) or MAX_ALLOCATION_PERCENT,
            MAX_ALLOCATION_PERCENT,
        )
        alloc_lots = math.floor(capital * allocation_pct / 100 / (entry * LOT_SIZE)) if entry else 0
        cash_lots = math.floor(available / (entry * LOT_SIZE * (1 + buy_fee_pct / 100))) if entry else 0
        lots = max(0,min(risk_lots,alloc_lots,cash_lots))
        if lots <= 0:
            raise ValueError("Sizing di bawah 1 lot setelah batas risiko/alokasi/modal.")
        shares = lots * LOT_SIZE
        fee = entry * shares * buy_fee_pct / 100
        cursor = connection.execute(
            """INSERT INTO sm_positions (
               ticker,universe_code,signal_time,entry_time,entry_price,initial_sl,current_sl,
               initial_risk_per_share,initial_lots,initial_shares,remaining_shares,
               risk_amount,allocation_value,entry_fee_pct,exit_fee_pct,entry_fee_remaining,
               partial_tp_trigger_r,weighted_rs_score,ihsg_rs_score,rs_difference,entry_reason
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                candidate["ticker"],candidate["universe_code"],
                candidate.get("signal_time") or datetime.now().astimezone().isoformat(timespec="seconds"),
                datetime.now().astimezone().isoformat(timespec="seconds"),
                entry,stop,stop,entry-stop,lots,shares,shares,
                risk_amount,shares*entry*(1+buy_fee_pct/100),buy_fee_pct,sell_fee_pct,
                fee,safe_number(settings.get("partial_tp_trigger_r")) or 3,
                safe_number(candidate.get("weighted_rs_score")),
                safe_number(candidate.get("ihsg_weighted_rs_score")),
                safe_number(candidate.get("rs_difference")),
                candidate.get("signal_reason"),
            ),
        )
        position_id = cursor.lastrowid
        connection.execute(
            """INSERT INTO sm_trade_transactions
               (position_id,ticker,event_time,event_type,price,shares,lots,fee,reason)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (position_id,candidate["ticker"],datetime.now().astimezone().isoformat(),
             "BUY",entry,shares,lots,fee,"Paper trade: dikonfirmasi pengguna."),
        )
        connection.commit()
        return position_id, lots
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_paper_positions(
    rows,
    *,
    scan_time,
    partial_tp_trigger_r=3,
    daily_close_confirmed=False,
    database_file=V3_DATABASE_FILE,
):
    by_ticker = {
        str(row.get("Ticker") or row.get("ticker") or "").upper(): row for row in rows
    }
    connection = get_v3_connection(database_file)
    updated = []
    try:
        connection.execute("BEGIN IMMEDIATE")
        positions = connection.execute(
            """SELECT * FROM sm_positions
               WHERE status IN ('OPEN','PARTIAL_TP','BREAK_EVEN','TRAILING')"""
        ).fetchall()
        for position in positions:
            row = by_ticker.get(position["ticker"])
            if not row:
                continue
            price = _column(row,"Last Price","Close","close")
            if price is None or price <= 0:
                continue
            shares = position["remaining_shares"]
            status = position["status"]
            reason = None
            event_type = None
            exit_price = price
            ma8 = _column(row,"MA8 Daily","MA8","ma8")
            if price <= position["current_sl"]:
                reason, event_type = (
                    ("BREAK_EVEN","BREAKEVEN_EXIT") if position["partial_taken"]
                    and price >= position["entry_price"] else ("INITIAL_STOP_LOSS","STOP_LOSS")
                )
            elif position["partial_taken"] and daily_close_confirmed and ma8 is not None and price < ma8:
                reason, event_type = "MA8_DAILY_TRAIL","TRAILING_EXIT"
            elif (
                not position["partial_taken"]
                and (price-position["entry_price"])/position["initial_risk_per_share"]
                >= (safe_number(partial_tp_trigger_r) or position["partial_tp_trigger_r"])
            ):
                partial_shares = (position["initial_shares"] * 15 // 100 // LOT_SIZE) * LOT_SIZE
                if partial_shares == 0 and position["initial_shares"] >= 2 * LOT_SIZE:
                    partial_shares = LOT_SIZE
                partial_shares = min(partial_shares, shares)
                if partial_shares == 0:
                    connection.execute(
                        """UPDATE sm_positions SET current_sl=entry_price,
                           partial_taken=1,partial_time=?,partial_price=?,partial_shares=0,
                           status='BREAK_EVEN' WHERE id=?""",
                        (scan_time,price,position["id"]),
                    )
                    connection.execute(
                        """INSERT INTO sm_trade_logs
                           (position_id,ticker,event_time,level,message)
                           VALUES (?,?,?,'INFO',?)""",
                        (
                            position["id"],position["ticker"],scan_time,
                            "3R reached; a 15% partial would be less than one lot, "
                            "so the full lot remains and stop moves to break-even.",
                        ),
                    )
                    updated.append(position["id"])
                    continue
                if partial_shares >= LOT_SIZE and shares - partial_shares >= 0:
                    sell_fee = price * partial_shares * position["exit_fee_pct"] / 100
                    allocated_buy_fee = position["entry_fee_remaining"] * partial_shares / shares
                    partial_pnl = (
                        (price-position["entry_price"])*partial_shares
                        - sell_fee-allocated_buy_fee
                    )
                    connection.execute(
                        """UPDATE sm_positions SET
                           remaining_shares=remaining_shares-?,current_sl=entry_price,
                           partial_taken=1,partial_time=?,partial_price=?,partial_shares=?,
                           entry_fee_remaining=entry_fee_remaining-?,realized_pnl=realized_pnl+?,
                           status='PARTIAL_TP' WHERE id=?""",
                        (partial_shares,scan_time,price,partial_shares,allocated_buy_fee,
                         partial_pnl,position["id"]),
                    )
                    connection.execute(
                        """INSERT INTO sm_trade_transactions
                           (position_id,ticker,event_time,event_type,price,shares,lots,fee,pnl,reason)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (position["id"],position["ticker"],scan_time,"PARTIAL_TP",price,
                         partial_shares,partial_shares//LOT_SIZE,sell_fee,partial_pnl,"TARGET_R"),
                    )
                    updated.append(position["id"])
                    continue
            else:
                if position["partial_taken"] and status == "PARTIAL_TP" and ma8 is not None and price >= ma8:
                    connection.execute(
                        "UPDATE sm_positions SET status='TRAILING' WHERE id=?",
                        (position["id"],),
                    )
                continue

            if reason:
                sell_fee = exit_price * shares * position["exit_fee_pct"] / 100
                realized = (
                    (exit_price-position["entry_price"])*shares
                    - sell_fee-position["entry_fee_remaining"]
                )
                connection.execute(
                    """UPDATE sm_positions SET remaining_shares=0,realized_pnl=realized_pnl+?,
                       entry_fee_remaining=0,status=?,exit_time=?,exit_price=?,exit_reason=?
                       WHERE id=?""",
                    (realized,"CLOSED_SL" if "STOP" in reason else
                     "CLOSED_TRAILING" if reason == "MA8_DAILY_TRAIL" else "CLOSED",
                     scan_time,exit_price,reason,position["id"]),
                )
                connection.execute(
                    """INSERT INTO sm_trade_transactions
                       (position_id,ticker,event_time,event_type,price,shares,lots,fee,pnl,reason)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (position["id"],position["ticker"],scan_time,event_type,exit_price,
                     shares,shares//LOT_SIZE,sell_fee,realized,reason),
                )
                updated.append(position["id"])
        connection.commit()
        return updated
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def load_trade_history(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        return [dict(row) for row in connection.execute(
            """SELECT p.*,
                      COALESCE((SELECT SUM(t.pnl) FROM sm_trade_transactions t
                                WHERE t.position_id=p.id AND t.pnl IS NOT NULL),0) AS total_realized_pnl
               FROM sm_positions p ORDER BY p.entry_time DESC"""
        )]
    finally:
        connection.close()


def load_latest_live_rows(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        return [
            {**json.loads(row["row_json"]), "Ticker": row["ticker"]}
            for row in connection.execute(
                "SELECT ticker,row_json FROM sm_live_snapshot ORDER BY ticker"
            )
        ]
    finally:
        connection.close()
