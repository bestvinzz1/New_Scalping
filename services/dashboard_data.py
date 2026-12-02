"""Read-only queries used by the local Streamlit dashboard."""

import json
import sqlite3
import zlib

import pandas as pd

from core.database import DATABASE_FILE
from services.position_metrics import calculate_position_metrics, safe_number
from services.scalping_rules import (
    compute_avg_price,
    compute_bow_buy_levels,
    compute_cmp_atr_ratio,
    compute_sell_levels,
    compute_stk_atr_ratio,
)

LEGACY_DATABASE_FILE = DATABASE_FILE.parents[2] / "data" / "scalping.db"


def _connection(database_file=DATABASE_FILE):
    connection = sqlite3.connect(database_file, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def _database_sources():
    sources = [("Database aktif", DATABASE_FILE)]
    if LEGACY_DATABASE_FILE.exists() and LEGACY_DATABASE_FILE != DATABASE_FILE:
        sources.append(("Database historis", LEGACY_DATABASE_FILE))
    return sources


def number(value, default=0.0):
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def load_current_positions():
    connection = _connection()
    try:
        record = connection.execute(
            "SELECT state_json, updated_at FROM scalping_state WHERE id=1"
        ).fetchone()
    except sqlite3.OperationalError:
        return pd.DataFrame(), None
    finally:
        connection.close()

    if not record:
        return pd.DataFrame(), None
    try:
        state = json.loads(record["state_json"])
    except (json.JSONDecodeError, TypeError):
        return pd.DataFrame(), record["updated_at"]

    output = []
    for ticker, row in state.get("previous_map", {}).items():
        entry = safe_number(row.get("_entry_price"))
        last = safe_number(row.get("Last Price"))
        if last is None:
            last = safe_number(row.get("Close"))
        return_pct = (
            (last / entry - 1) * 100
            if entry is not None and entry > 0 and last is not None and last > 0
            else None
        )
        week_low = safe_number(row.get("52 Week Low"))
        week_high = safe_number(row.get("52 Week High"))
        support_1 = safe_number(row.get("S1"))
        if support_1 is None or support_1 <= 0:
            support_1 = week_low if week_low is not None and week_low > 0 else None
        support_2 = safe_number(row.get("S2"))
        if support_2 is not None and support_2 <= 0:
            support_2 = None
        resistance_1 = safe_number(row.get("R1"))
        if resistance_1 is None or resistance_1 <= 0:
            resistance_1 = week_high if week_high is not None and week_high > 0 else None
        resistance_2 = safe_number(row.get("R2"))
        if resistance_2 is not None and resistance_2 <= 0:
            resistance_2 = None
        supports = [level for level in (support_1, support_2) if level is not None and last is not None and level <= last]
        resistances = [level for level in (resistance_1, resistance_2) if level is not None and last is not None and level >= last]
        nearest_support = max(supports) if supports else None
        nearest_resistance = min(resistances) if resistances else None
        volatility_atr_pct = safe_number(row.get("Volatility ATR %"))
        atr_metrics = calculate_position_metrics(
            last,
            entry,
            support_1,
            resistance_1,
            volatility_atr_pct,
        )
        value = safe_number(row.get("Value"))
        if value is not None:
            value_bio = value / 1_000_000_000
        else:
            value_bio = safe_number(row.get("Value (Bio)"))

        avg_price = compute_avg_price(row)
        high_price = safe_number(row.get("DEBUG Daily High", row.get("High")))
        low_price = safe_number(row.get("DEBUG Daily Low", row.get("Low")))
        bow_info = compute_bow_buy_levels(last, avg_price)
        sell_info = compute_sell_levels(
            last, high_price, low_price,
            buy_price=entry, avg_price=avg_price,
        )

        position = {
            "Ticker": ticker,
            "Rank": safe_number(row.get("_market_value_rank")),
            "Entry price": entry,
            "Entry time": row.get("_entry_time"),
            "Avg Price": avg_price,
            "STK(ATR)": compute_stk_atr_ratio(row),
            "CMP(ATR)": compute_cmp_atr_ratio(row),
            "BUY": bow_info["buy_status"],
            "BOW": bow_info["bow_range"],
            "Warning": sell_info["warning_status"],
            "Support 1": support_1,
            "Support 2": support_2,
            "Distance to support (%)": (
                (last - nearest_support) / last * 100
                if last is not None and last > 0 and nearest_support is not None else None
            ),
            "Last price": last,
            "Resistance 1": resistance_1,
            "Resistance 2": resistance_2,
            "Distance to resistance (%)": (
                (nearest_resistance - last) / last * 100
                if last is not None and last > 0 and nearest_resistance is not None else None
            ),
            "Return since entry (%)": return_pct,
            "Today (%)": safe_number(row.get("Today %")),
            "Value (Bio)": value_bio,
            "Val / 13D (x)": safe_number(row.get("Value Ratio 13D", row.get("Value Ratio 30D"))),
            "Stock position (%)": safe_number(row.get("Stock Position %")),
            "Composite (%)": safe_number(row.get("Composite %")),
            "Volatility ATR (%)": volatility_atr_pct,
            "Range (%)": safe_number(row.get("Range %")),
            "Haka/Haki (%)": safe_number(row.get("Haka/Haki %")),
            "Val 15m (%)": safe_number(row.get("_val_15m_pct", row.get("_vol_15m_pct"))),
            "Delta Haka 15m": safe_number(row.get("_delta_haka_15m")),
            "Haka Signal": row.get("_haka_signal") or "",
            "Stock 75%": safe_number(row.get("Stock 75%")),
            "Stock 90%": safe_number(row.get("Stock 90%")),
            "Stock 50%": safe_number(row.get("Stock 50%")),
            "52 Week Low": week_low,
            "52 Week High": week_high,
            "Previous Structure": row.get("Previous Structure"),
            "Previous Structure Price": safe_number(row.get("Previous Structure Price")),
            "Last Structure": row.get("Last Structure"),
            "Last Structure Price": safe_number(row.get("Last Structure Price")),
            "Chart Status": row.get("Chart Status"),
        }
        position.update(atr_metrics)
        output.append(position)
    frame = pd.DataFrame(output)
    if not frame.empty and "Value (Bio)" in frame:
        frame = frame.sort_values("Value (Bio)", ascending=False, na_position="last").reset_index(drop=True)
        if "Rank" not in frame or frame["Rank"].isna().all():
            frame["Rank"] = range(1, len(frame) + 1)
    elif not frame.empty:
        if "Rank" not in frame or frame["Rank"].isna().all():
            frame["Rank"] = range(1, len(frame) + 1)
    return frame, record["updated_at"]


def load_current_buy_list():
    """Load active Buy List positions from buy_list_state."""
    connection = _connection()
    try:
        record = connection.execute(
            "SELECT state_json, updated_at FROM buy_list_state WHERE id=1"
        ).fetchone()
    except sqlite3.OperationalError:
        return pd.DataFrame(), None
    finally:
        connection.close()

    if not record:
        return pd.DataFrame(), None
    try:
        payload = json.loads(record["state_json"])
    except (json.JSONDecodeError, TypeError):
        return pd.DataFrame(), record["updated_at"]

    rows = []
    for ticker, item in payload.get("active_buys", {}).items():
        buy_price = safe_number(item.get("buy_price"))
        last_price = safe_number(item.get("last_price"))
        return_pct = (
            ((last_price / buy_price) - 1) * 100
            if buy_price and last_price and buy_price > 0
            else safe_number(item.get("return_pct"))
        )
        rows.append({
            "Ticker": ticker,
            "Buy price": buy_price,
            "Highest": safe_number(item.get("highest_since_buy")),
            "Lowest": safe_number(item.get("lowest_since_buy")),
            "Last Price": last_price,
            "Return since buy (%)": return_pct,
            "Avg Price": safe_number(item.get("avg_price")),
            "BOW": item.get("bow_range") or "-",
            "SL (-3%)": safe_number(item.get("sl_price")),
            "Warning Sell (1/3)": safe_number(item.get("warning_price")),
            "Trailing Sell (1/2)": safe_number(item.get("trailing_price")),
            "Warning": item.get("warning_status", "OK"),
            "Buy time": item.get("buy_time", ""),
        })
    if not rows:
        return pd.DataFrame(), record["updated_at"]
    return pd.DataFrame(rows), record["updated_at"]


def load_buy_sell_history(from_date=None, to_date=None, ticker=None, limit=2000):
    """Load closed and open Buy-Sell trades from buy_sell_history."""
    connection = _connection()
    clauses = ["1=1"]
    params = []
    if from_date:
        clauses.append("substr(buy_time, 1, 10) >= ?")
        params.append(str(from_date))
    if to_date:
        clauses.append("substr(buy_time, 1, 10) <= ?")
        params.append(str(to_date))
    if ticker:
        clauses.append("ticker = ?")
        params.append(str(ticker).strip().upper())

    sql = f"""
        SELECT ticker, buy_time, buy_price, sell_time, sell_price, sell_reason,
               return_pct, duration_seconds, outcome, highest_since_buy,
               lowest_since_buy, highest_pct, lowest_pct, filter_entry_price,
               entry_value_rank
        FROM buy_sell_history
        WHERE {' AND '.join(clauses)}
        ORDER BY buy_time DESC, id DESC
        LIMIT ?
    """
    params.append(int(limit))
    try:
        rows = connection.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return pd.DataFrame()
    finally:
        connection.close()

    if not rows:
        return pd.DataFrame()

    data = []
    for r in rows:
        dur_sec = safe_number(r["duration_seconds"])
        data.append({
            "Ticker": r["ticker"],
            "Buy Time": r["buy_time"],
            "Buy Price": safe_number(r["buy_price"]),
            "Sell Time": r["sell_time"] or "OPEN",
            "Sell Price": safe_number(r["sell_price"]),
            "Sell Reason": r["sell_reason"] or "ACTIVE",
            "Return (%)": safe_number(r["return_pct"]),
            "Outcome": r["outcome"] or "OPEN",
            "Highest": safe_number(r["highest_since_buy"]),
            "Highest (%)": safe_number(r["highest_pct"]),
            "Lowest": safe_number(r["lowest_since_buy"]),
            "Lowest (%)": safe_number(r["lowest_pct"]),
            "Durasi (menit)": round(dur_sec / 60.0, 1) if dur_sec is not None else None,
            "Filter Entry": safe_number(r["filter_entry_price"]),
            "Rank IHSG": safe_number(r["entry_value_rank"]),
        })
    return pd.DataFrame(data)



def summarize_rank_buckets(df, rank_col="Rank IHSG", return_col="Return (%)", outcome_col="Outcome"):
    """Group trades into Top 1-10, Top 11-20, Top 21-30, and Rank > 30 by IHSG Value Rank."""
    buckets = [
        ("Top 1 - 10", lambda r: 1 <= r <= 10),
        ("Top 11 - 20", lambda r: 11 <= r <= 20),
        ("Top 21 - 30", lambda r: 21 <= r <= 30),
        ("Rank > 30", lambda r: r > 30),
    ]
    rows = []
    if df.empty or rank_col not in df.columns:
        return pd.DataFrame(columns=[
            "Top Value IHSG", "Total", "Closed", "Win", "Loss",
            "Winrate (%)", "Avg Return (%)", "Total Return (%)", "Profit Factor",
        ])

    work = df[df[rank_col].notna()].copy()
    for label, pred in buckets:
        sub = work[work[rank_col].map(lambda x: pred(int(x)) if safe_number(x) is not None else False)]
        closed = sub[sub[outcome_col].isin(["WIN", "LOSS"])] if outcome_col in sub.columns else sub
        wins = int((closed[outcome_col] == "WIN").sum()) if not closed.empty else 0
        losses = int((closed[outcome_col] == "LOSS").sum()) if not closed.empty else 0
        closed_cnt = len(closed)
        rets = closed[return_col].dropna() if (not closed.empty and return_col in closed.columns) else pd.Series(dtype=float)
        winrate = (wins / closed_cnt * 100.0) if closed_cnt else 0.0
        avg_ret = float(rets.mean()) if not rets.empty else 0.0
        tot_ret = float(rets.sum()) if not rets.empty else 0.0
        gross_win = float(rets[rets > 0].sum()) if not rets.empty else 0.0
        gross_loss = abs(float(rets[rets < 0].sum())) if not rets.empty else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)
        rows.append({
            "Top Value IHSG": label,
            "Total": len(sub),
            "Closed": closed_cnt,
            "Win": wins,
            "Loss": losses,
            "Winrate (%)": round(winrate, 1),
            "Avg Return (%)": round(avg_ret, 2),
            "Total Return (%)": round(tot_ret, 2),
            "Profit Factor": round(pf, 2),
        })
    return pd.DataFrame(rows)


def load_screener_episodes(from_date=None, to_date=None, ticker=None, limit=2000):
    """Load Scalping Filter episodes from screener_history."""
    connection = _connection()
    clauses = ["1=1"]
    params = []
    if from_date:
        clauses.append("substr(entry_time, 1, 10) >= ?")
        params.append(str(from_date))
    if to_date:
        clauses.append("substr(entry_time, 1, 10) <= ?")
        params.append(str(to_date))
    if ticker:
        clauses.append("ticker = ?")
        params.append(str(ticker).strip().upper())

    sql = f"""
        SELECT ticker, entry_type, entry_time, entry_price, entry_value_bio,
               entry_value_rank,
               exit_time, exit_price, exit_reason, return_pct, duration_seconds,
               outcome, highest_price, lowest_price, max_favorable_pct, max_adverse_pct
        FROM screener_history
        WHERE {' AND '.join(clauses)}
        ORDER BY entry_time DESC, id DESC
        LIMIT ?
    """
    params.append(int(limit))
    try:
        rows = connection.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return pd.DataFrame()
    finally:
        connection.close()

    if not rows:
        return pd.DataFrame()

    data = []
    for r in rows:
        dur_sec = safe_number(r["duration_seconds"])
        data.append({
            "Ticker": r["ticker"],
            "Entry Type": r["entry_type"],
            "Entry Time": r["entry_time"],
            "Entry Price": safe_number(r["entry_price"]),
            "Entry Value (Bio)": safe_number(r["entry_value_bio"]),
            "Rank IHSG": safe_number(r["entry_value_rank"]),
            "Exit Time": r["exit_time"] or "OPEN",
            "Exit Price": safe_number(r["exit_price"]),
            "Exit Reason": r["exit_reason"] or "ACTIVE",
            "Return (%)": safe_number(r["return_pct"]),
            "Outcome": r["outcome"] or "OPEN",
            "Highest": safe_number(r["highest_price"]),
            "Highest (%)": safe_number(r["max_favorable_pct"]),
            "Lowest": safe_number(r["lowest_price"]),
            "Lowest (%)": safe_number(r["max_adverse_pct"]),
            "Durasi (menit)": round(dur_sec / 60.0, 1) if dur_sec is not None else None,
        })
    return pd.DataFrame(data)



def summarize_rank_buckets(df, rank_col="Rank IHSG", return_col="Return (%)", outcome_col="Outcome"):
    """Group trades into Top 1-10, Top 11-20, Top 21-30, and Rank > 30 by IHSG Value Rank."""
    buckets = [
        ("Top 1 - 10", lambda r: 1 <= r <= 10),
        ("Top 11 - 20", lambda r: 11 <= r <= 20),
        ("Top 21 - 30", lambda r: 21 <= r <= 30),
        ("Rank > 30", lambda r: r > 30),
    ]
    rows = []
    if df.empty or rank_col not in df.columns:
        return pd.DataFrame(columns=[
            "Top Value IHSG", "Total", "Closed", "Win", "Loss",
            "Winrate (%)", "Avg Return (%)", "Total Return (%)", "Profit Factor",
        ])

    work = df[df[rank_col].notna()].copy()
    for label, pred in buckets:
        sub = work[work[rank_col].map(lambda x: pred(int(x)) if safe_number(x) is not None else False)]
        closed = sub[sub[outcome_col].isin(["WIN", "LOSS"])] if outcome_col in sub.columns else sub
        wins = int((closed[outcome_col] == "WIN").sum()) if not closed.empty else 0
        losses = int((closed[outcome_col] == "LOSS").sum()) if not closed.empty else 0
        closed_cnt = len(closed)
        rets = closed[return_col].dropna() if (not closed.empty and return_col in closed.columns) else pd.Series(dtype=float)
        winrate = (wins / closed_cnt * 100.0) if closed_cnt else 0.0
        avg_ret = float(rets.mean()) if not rets.empty else 0.0
        tot_ret = float(rets.sum()) if not rets.empty else 0.0
        gross_win = float(rets[rets > 0].sum()) if not rets.empty else 0.0
        gross_loss = abs(float(rets[rets < 0].sum())) if not rets.empty else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)
        rows.append({
            "Top Value IHSG": label,
            "Total": len(sub),
            "Closed": closed_cnt,
            "Win": wins,
            "Loss": losses,
            "Winrate (%)": round(winrate, 1),
            "Avg Return (%)": round(avg_ret, 2),
            "Total Return (%)": round(tot_ret, 2),
            "Profit Factor": round(pf, 2),
        })
    return pd.DataFrame(rows)


def load_haka_haki_events(limit=150):
    """Load recent Haka/Haki spike events from haka_haki_events."""
    connection = _connection()
    try:
        rows = connection.execute("""
            SELECT event_time, ticker, signal_type, price, vol_15m_pct,
                   delta_value_bio, haka_now, haka_prev, delta_haka, strength, in_buy_list
            FROM haka_haki_events
            ORDER BY id DESC
            LIMIT ?
        """, (int(limit),)).fetchall()
    except sqlite3.OperationalError:
        return pd.DataFrame()
    finally:
        connection.close()

    if not rows:
        return pd.DataFrame()

    data = []
    for r in rows:
        data.append({
            "Waktu": r["event_time"],
            "Ticker": r["ticker"],
            "Sinyal": r["signal_type"],
            "Harga": safe_number(r["price"]),
            "Val 15m (%)": safe_number(r["vol_15m_pct"]),
            "ΔValue 15m (B)": safe_number(r["delta_value_bio"]),
            "Haka Now (%)": safe_number(r["haka_now"]),
            "Haka Prev (%)": safe_number(r["haka_prev"]),
            "ΔHaka 15m (%)": safe_number(r["delta_haka"]),
            "Buy List": "YA" if r["in_buy_list"] else "-",
        })
    return pd.DataFrame(data)



def summarize_rank_buckets(df, rank_col="Rank IHSG", return_col="Return (%)", outcome_col="Outcome"):
    """Group trades into Top 1-10, Top 11-20, Top 21-30, and Rank > 30 by IHSG Value Rank."""
    buckets = [
        ("Top 1 - 10", lambda r: 1 <= r <= 10),
        ("Top 11 - 20", lambda r: 11 <= r <= 20),
        ("Top 21 - 30", lambda r: 21 <= r <= 30),
        ("Rank > 30", lambda r: r > 30),
    ]
    rows = []
    if df.empty or rank_col not in df.columns:
        return pd.DataFrame(columns=[
            "Top Value IHSG", "Total", "Closed", "Win", "Loss",
            "Winrate (%)", "Avg Return (%)", "Total Return (%)", "Profit Factor",
        ])

    work = df[df[rank_col].notna()].copy()
    for label, pred in buckets:
        sub = work[work[rank_col].map(lambda x: pred(int(x)) if safe_number(x) is not None else False)]
        closed = sub[sub[outcome_col].isin(["WIN", "LOSS"])] if outcome_col in sub.columns else sub
        wins = int((closed[outcome_col] == "WIN").sum()) if not closed.empty else 0
        losses = int((closed[outcome_col] == "LOSS").sum()) if not closed.empty else 0
        closed_cnt = len(closed)
        rets = closed[return_col].dropna() if (not closed.empty and return_col in closed.columns) else pd.Series(dtype=float)
        winrate = (wins / closed_cnt * 100.0) if closed_cnt else 0.0
        avg_ret = float(rets.mean()) if not rets.empty else 0.0
        tot_ret = float(rets.sum()) if not rets.empty else 0.0
        gross_win = float(rets[rets > 0].sum()) if not rets.empty else 0.0
        gross_loss = abs(float(rets[rets < 0].sum())) if not rets.empty else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)
        rows.append({
            "Top Value IHSG": label,
            "Total": len(sub),
            "Closed": closed_cnt,
            "Win": wins,
            "Loss": losses,
            "Winrate (%)": round(winrate, 1),
            "Avg Return (%)": round(avg_ret, 2),
            "Total Return (%)": round(tot_ret, 2),
            "Profit Factor": round(pf, 2),
        })
    return pd.DataFrame(rows)


def load_latest_scan():
    connection = _connection()
    try:
        row = connection.execute("""
            SELECT id, scan_time, trade_date, raw_row_count, today_row_count,
                   candidate_count, active_count, entry_count, reentry_count, exit_count
            FROM scan_runs ORDER BY id DESC LIMIT 1
        """).fetchone()
        return dict(row) if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        connection.close()


def load_latest_scan_entries():
    """Return entry/re-entry signals from the most recently saved scan."""
    connection = _connection()
    try:
        rows = connection.execute("""
            SELECT e.ticker, e.event_type
            FROM signal_events e
            JOIN scan_runs r ON r.id = e.scan_id
            WHERE e.scan_id = (SELECT MAX(id) FROM scan_runs)
              AND e.event_type IN ('NEW_IN', 'RE_ENTRY')
            ORDER BY e.id
        """).fetchall()
        return {row["ticker"]: row["event_type"] for row in rows}
    except sqlite3.OperationalError:
        return {}
    finally:
        connection.close()


def load_latest_scan_prices():
    """Return prices from the latest full scan, including tickers no longer active."""
    connection = _connection()
    try:
        rows = connection.execute("""
            SELECT ticker, last_price
            FROM scan_observations
            WHERE scan_id = (SELECT MAX(id) FROM scan_runs)
              AND is_today=1
              AND last_price IS NOT NULL AND last_price > 0
        """).fetchall()
        return {
            row["ticker"]: row["last_price"]
            for row in rows
        }
    finally:
        connection.close()


def load_latest_scan_universe(database_file=DATABASE_FILE):
    """Load every ticker and source row from the latest complete scan."""
    connection = _connection(database_file)
    try:
        rows = connection.execute("""
            SELECT ticker, row_json
            FROM scan_observations
            WHERE scan_id = (SELECT MAX(id) FROM scan_runs)
              AND is_today=1
            ORDER BY ticker
        """).fetchall()
    finally:
        connection.close()

    output = []
    for record in rows:
        try:
            row_json = record["row_json"]
            if isinstance(row_json, bytes):
                row_json = zlib.decompress(row_json).decode("utf-8")
            row = json.loads(row_json)
        except (TypeError, ValueError, zlib.error, UnicodeDecodeError):
            continue
        if not isinstance(row, dict):
            continue
        row["Ticker"] = str(record["ticker"]).strip().upper()
        output.append(row)
    return pd.DataFrame(output)


def load_recent_notifications(limit=30):
    """Load recent C==H candidate alerts and entry events for the monitor table."""
    connection = _connection()
    try:
        latest = connection.execute("""
            SELECT event_time, ticker, price, event_type FROM (
                SELECT r.scan_time AS event_time, o.ticker,
                       o.last_price AS price, 'C==H' AS event_type,
                       r.id AS source_id, 1 AS source_order
                FROM scan_observations o
                JOIN scan_runs r ON r.id=o.scan_id
                WHERE o.close_high=1 AND o.entry_candidate=1
                  AND o.was_active=0 AND o.is_today=1
                  AND r.id >= COALESCE((SELECT MAX(id) - 500 FROM scan_runs), 0)
                UNION ALL
                SELECT event_time, ticker, price, event_type,
                       id AS source_id, 2 AS source_order
                FROM signal_events
                WHERE event_type IN ('NEW_IN', 'RE_ENTRY')
                  AND id >= COALESCE((SELECT MAX(id) - 500 FROM signal_events), 0)
            ) ORDER BY event_time DESC, source_order DESC, source_id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [dict(row) for row in latest]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def load_history(from_date=None, to_date=None, ticker=None, limit=5000):
    results = []
    columns = {
        "ticker": "Ticker",
        "entry_type": "Type",
        "entry_time": "Entry",
        "entry_price": "Entry price",
        "entry_rank": "Rank",
        "entry_value_bio": "Entry value (Bio)",
        "exit_time": "Exit",
        "exit_price": "Exit price",
        "exit_reason": "Exit reason",
        "return_pct": "Return (%)",
        "duration_seconds": "Duration (sec)",
        "max_favorable_pct": "Max favorable (%)",
        "max_adverse_pct": "Max adverse (%)",
        "outcome": "Outcome",
    }
    for source_name, database_file in _database_sources():
        connection = sqlite3.connect(database_file, timeout=5)
        try:
            available = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(screener_history)"
                ).fetchall()
            }
            if not available:
                continue

            clauses = []
            params = []
            if from_date:
                clauses.append("date(entry_time) >= date(?)")
                params.append(str(from_date))
            if to_date:
                clauses.append("date(entry_time) <= date(?)")
                params.append(str(to_date))
            if ticker:
                clauses.append("ticker = ?")
                params.append(ticker.strip().upper())
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            selected = ", ".join(
                f'"{name}" AS "{label}"' if name in available
                else f'NULL AS "{label}"'
                for name, label in columns.items()
            )
            query = (
                f"SELECT {selected} FROM screener_history{where} "
                "ORDER BY entry_time DESC LIMIT ?"
            )
            frame = pd.read_sql_query(query, connection, params=params + [limit])
            if not frame.empty:
                frame.insert(0, "Database", source_name)
                results.append(frame)
        except sqlite3.OperationalError:
            # An older or not-yet-initialized archive may not have episode history.
            continue
        finally:
            connection.close()
    if not results:
        return pd.DataFrame(columns=["Database", "Ticker", "Type", "Entry", "Entry price", "Rank", "Entry value (Bio)", "Exit", "Exit price", "Exit reason", "Return (%)", "Duration (sec)", "Max favorable (%)", "Max adverse (%)", "Outcome"])
    return pd.concat(results, ignore_index=True).sort_values("Entry", ascending=False).head(limit)


def load_forward_performance(from_date=None, to_date=None, ticker=None):
    clauses = ["s.event_type IN ('NEW_IN', 'RE_ENTRY')"]
    params = []
    if from_date:
        clauses.append("date(s.event_time) >= date(?)")
        params.append(str(from_date))
    if to_date:
        clauses.append("date(s.event_time) <= date(?)")
        params.append(str(to_date))
    if ticker:
        clauses.append("p.ticker = ?")
        params.append(ticker.strip().upper())
    combined = {}
    query = """
        SELECT p.target_seconds,
               COUNT(*) AS signals,
               SUM(CASE WHEN p.status='DONE' AND p.return_pct IS NOT NULL THEN 1 ELSE 0 END) AS measured,
               SUM(CASE WHEN p.status='DONE' AND p.return_pct > 0 THEN 1 ELSE 0 END) AS wins,
               SUM(CASE WHEN p.status='DONE' THEN p.return_pct ELSE 0 END) AS return_sum
        FROM signal_performance p
        JOIN signal_events s ON s.id=p.signal_id
        WHERE """ + " AND ".join(clauses) + " GROUP BY p.target_seconds"
    for _, database_file in _database_sources():
        connection = sqlite3.connect(database_file, timeout=5)
        try:
            rows = connection.execute(query, params).fetchall()
        except sqlite3.OperationalError:
            continue
        finally:
            connection.close()
        for target, signals, measured, wins, return_sum in rows:
            aggregate = combined.setdefault(target, [0, 0, 0, 0.0])
            aggregate[0] += signals or 0
            aggregate[1] += measured or 0
            aggregate[2] += wins or 0
            aggregate[3] += return_sum or 0.0

    return pd.DataFrame([
        {
            "Target (sec)": target,
            "Signals": values[0],
            "Measured": values[1],
            "Wins": values[2],
            "Average return (%)": values[3] / values[1] if values[1] else None,
        }
        for target, values in sorted(combined.items())
    ])


def load_snapshot_date_range():
    connection = _connection()
    try:
        return connection.execute(
            "SELECT MIN(trade_date), MAX(trade_date), COUNT(*) FROM scan_runs"
        ).fetchone()
    finally:
        connection.close()


def load_observations(from_date, to_date):
    connection = _connection()
    try:
        rows = connection.execute("""
            SELECT r.scan_time, o.ticker, o.is_today, o.row_json
            FROM scan_observations o
            JOIN scan_runs r ON r.id=o.scan_id
            WHERE r.trade_date >= ? AND r.trade_date <= ?
            ORDER BY r.scan_time, o.ticker
        """, (str(from_date), str(to_date))).fetchall()
        return [tuple(row) for row in rows]
    finally:
        connection.close()

def summarize_rank_buckets(df, rank_col="Rank IHSG", return_col="Return (%)", outcome_col="Outcome"):
    """Group trades into Top 1-10, Top 11-20, Top 21-30, and Rank > 30 by IHSG Value Rank."""
    buckets = [
        ("Top 1 - 10", lambda r: 1 <= r <= 10),
        ("Top 11 - 20", lambda r: 11 <= r <= 20),
        ("Top 21 - 30", lambda r: 21 <= r <= 30),
        ("Rank > 30", lambda r: r > 30),
    ]
    rows = []
    if df.empty or rank_col not in df.columns:
        return pd.DataFrame(columns=[
            "Top Value IHSG", "Total", "Closed", "Win", "Loss",
            "Winrate (%)", "Avg Return (%)", "Total Return (%)", "Profit Factor",
        ])

    work = df[df[rank_col].notna()].copy()
    for label, pred in buckets:
        sub = work[work[rank_col].map(lambda x: pred(int(x)) if safe_number(x) is not None else False)]
        closed = sub[sub[outcome_col].isin(["WIN", "LOSS"])] if outcome_col in sub.columns else sub
        wins = int((closed[outcome_col] == "WIN").sum()) if not closed.empty else 0
        losses = int((closed[outcome_col] == "LOSS").sum()) if not closed.empty else 0
        closed_cnt = len(closed)
        rets = closed[return_col].dropna() if (not closed.empty and return_col in closed.columns) else pd.Series(dtype=float)
        winrate = (wins / closed_cnt * 100.0) if closed_cnt else 0.0
        avg_ret = float(rets.mean()) if not rets.empty else 0.0
        tot_ret = float(rets.sum()) if not rets.empty else 0.0
        gross_win = float(rets[rets > 0].sum()) if not rets.empty else 0.0
        gross_loss = abs(float(rets[rets < 0].sum())) if not rets.empty else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)
        rows.append({
            "Top Value IHSG": label,
            "Total": len(sub),
            "Closed": closed_cnt,
            "Win": wins,
            "Loss": losses,
            "Winrate (%)": round(winrate, 1),
            "Avg Return (%)": round(avg_ret, 2),
            "Total Return (%)": round(tot_ret, 2),
            "Profit Factor": round(pf, 2),
        })
    return pd.DataFrame(rows)
