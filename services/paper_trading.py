"""Position sizing and persistence helpers for local paper trading."""

from datetime import datetime
import math
import sqlite3
from typing import Mapping

from core.database import DATABASE_FILE, ensure_paper_trade_schema, get_connection
from services.position_metrics import safe_number


def idx_tick_size(price):
    """Return the IDX regular-market tick size for a positive share price."""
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


def stop_loss_below_support(support_1, ticks=1):
    support = safe_number(support_1)
    tick = idx_tick_size(support)
    if support is None or tick is None or ticks < 1:
        return None
    return support - tick * int(ticks)


def passes_sizing_filters(
    price,
    support_1,
    resistance_1,
    value,
    *,
    range_pct=None,
    atr14_pct=None,
    universe_code=None,
):
    """Apply universe, liquidity, daily volatility, and S1/R1 entry rules."""
    last = safe_number(price)
    support = safe_number(support_1)
    resistance = safe_number(resistance_1)
    turnover = safe_number(value)
    daily_range = safe_number(range_pct)
    atr_percent = safe_number(atr14_pct)
    if (
        last is None or support is None or resistance is None or turnover is None
        or last <= 0 or support <= 0 or resistance <= 0
    ):
        return False
    if not str(universe_code or "").strip():
        return False
    if not any(
        volatility is not None and volatility > 5
        for volatility in (daily_range, atr_percent)
    ):
        return False
    distance_to_support = (last - support) / last * 100
    upside_to_resistance = (resistance - last) / last * 100
    return (
        0 <= distance_to_support <= 3
        and upside_to_resistance >= 25
        and turnover >= 2_500_000_000
    )


def calculate_position_size(
    entry_price,
    stop_loss,
    capital,
    risk_pct,
    allocation_pct,
    available_capital,
    fee_buy_pct=0.15,
):
    """Calculate whole lots bounded by trade risk, allocation, and cash."""
    entry = safe_number(entry_price)
    stop = safe_number(stop_loss)
    total_capital = safe_number(capital)
    risk_percent = safe_number(risk_pct)
    allocation_percent = safe_number(allocation_pct)
    available = safe_number(available_capital)
    buy_fee = safe_number(fee_buy_pct)

    result = {
        "risk_amount": None,
        "risk_per_share": None,
        "lots": 0,
        "shares": 0,
        "estimated_capital": 0.0,
        "cash_required": 0.0,
        "warning": None,
    }
    inputs = (entry, stop, total_capital, risk_percent, allocation_percent, available, buy_fee)
    if any(value is None for value in inputs):
        result["warning"] = "Data sizing tidak lengkap atau bukan angka."
        return result
    risk_percent = min(risk_percent, 0.3)
    allocation_percent = min(allocation_percent, 20.0)
    if (
        entry <= 0 or stop <= 0 or total_capital <= 0 or available <= 0
        or risk_percent <= 0 or allocation_percent <= 0 or buy_fee < 0
    ):
        result["warning"] = "Harga, modal, risk, dan alokasi harus lebih besar dari nol."
        return result

    risk_per_share = entry - stop
    if risk_per_share <= 0:
        result["warning"] = "Stop loss harus berada di bawah harga beli."
        return result

    risk_amount = total_capital * risk_percent / 100
    lot_value = entry * 100
    risk_lots = math.floor(risk_amount / (risk_per_share * 100))
    allocation_budget = total_capital * allocation_percent / 100
    allocation_lots = math.floor(allocation_budget / lot_value)
    cash_lots = math.floor(available / (lot_value * (1 + buy_fee / 100)))
    lots = max(0, min(risk_lots, allocation_lots, cash_lots))
    shares = lots * 100
    estimated_capital = shares * entry

    result.update({
        "risk_amount": risk_amount,
        "risk_per_share": risk_per_share,
        "lots": lots,
        "shares": shares,
        "estimated_capital": estimated_capital,
        "cash_required": estimated_capital * (1 + buy_fee / 100),
    })
    if lots == 0:
        result["warning"] = "Ukuran posisi di bawah 1 lot setelah batas risiko/alokasi/modal."
    return result


def calculate_net_pnl(entry_price, exit_price, lots, entry_fee_pct, exit_fee_pct):
    """Return net P/L in rupiah and net return percent after both fees."""
    lot_count = safe_number(lots)
    if lot_count is None:
        return None, None
    return calculate_net_pnl_shares(
        entry_price,
        exit_price,
        lot_count * 100,
        entry_fee_pct,
        exit_fee_pct,
    )


def calculate_net_pnl_shares(entry_price, exit_price, shares, entry_fee_pct, exit_fee_pct):
    """Return net P/L for an integer number of shares after both fees."""
    entry = safe_number(entry_price)
    exit_value = safe_number(exit_price)
    share_count = safe_number(shares)
    buy_fee = safe_number(entry_fee_pct)
    sell_fee = safe_number(exit_fee_pct)
    if (
        entry is None or exit_value is None or share_count is None
        or buy_fee is None or sell_fee is None
        or entry <= 0 or exit_value <= 0 or share_count <= 0
        or buy_fee < 0 or sell_fee < 0
    ):
        return None, None

    invested = entry * share_count * (1 + buy_fee / 100)
    proceeds = exit_value * share_count * (1 - sell_fee / 100)
    pnl = proceeds - invested
    if not math.isfinite(pnl) or invested <= 0:
        return None, None
    return pnl, pnl / invested * 100


def _trade_record(row):
    return dict(row)


def load_paper_trades(database_file=DATABASE_FILE, limit=5000):
    connection = get_connection(database_file)
    connection.row_factory = sqlite3.Row
    try:
        ensure_paper_trade_schema(connection)
        connection.commit()
        rows = connection.execute(
            "SELECT * FROM paper_trades ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [_trade_record(row) for row in rows]
    finally:
        connection.close()


def create_paper_trade(
    *,
    ticker,
    entry_price,
    sl_price,
    tp_price,
    lots,
    reason,
    signal_time=None,
    confidence=None,
    signal_reason=None,
    entry_fee_pct=0.15,
    exit_fee_pct=0.25,
    risk_amount=None,
    universe_code=None,
    daily_value=None,
    ma8_daily=None,
    entry_time=None,
    database_file=DATABASE_FILE,
):
    """Create one OPEN paper position, rejecting a duplicate open ticker."""
    symbol = str(ticker).strip().upper()
    entry = safe_number(entry_price)
    stop = safe_number(sl_price)
    target = safe_number(tp_price)
    lot_count = safe_number(lots)
    buy_fee = safe_number(entry_fee_pct)
    sell_fee = safe_number(exit_fee_pct)
    score = safe_number(confidence)
    risk = safe_number(risk_amount)
    if (
        not symbol or entry is None or stop is None or target is None
        or lot_count is None or entry <= 0 or stop <= 0 or target <= entry
        or stop >= entry or lot_count < 1 or lot_count != int(lot_count)
        or buy_fee is None or sell_fee is None or buy_fee < 0 or sell_fee < 0
    ):
        raise ValueError("Parameter paper trade tidak valid.")

    connection = get_connection(database_file)
    try:
        ensure_paper_trade_schema(connection)
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM paper_trades WHERE ticker=? AND status='OPEN' LIMIT 1",
            (symbol,),
        ).fetchone()
        if exists:
            raise ValueError(f"{symbol} sudah memiliki posisi paper terbuka.")
        cursor = connection.execute("""
            INSERT INTO paper_trades (
                ticker, signal_time, entry_time, entry_price, sl_price,
                initial_sl_price, tp_price, lots, status, reason, confidence, signal_reason,
                entry_fee_pct, exit_fee_pct, risk_amount, remaining_shares,
                universe_code, daily_value, ma8_daily
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            symbol,
            signal_time,
            entry_time or datetime.now().astimezone().isoformat(timespec="seconds"),
            entry,
            stop,
            stop,
            target,
            int(lot_count),
            reason,
            score,
            signal_reason,
            buy_fee,
            sell_fee,
            risk,
            int(lot_count) * 100,
            str(universe_code or "").strip() or None,
            safe_number(daily_value),
            safe_number(ma8_daily),
        ))
        connection.commit()
        return cursor.lastrowid
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def trade_pnl_at_price(trade, exit_price):
    """Calculate realized partial plus unrealized remaining-position P/L."""
    total_shares = int(trade["lots"]) * 100
    remaining_shares = trade.get("remaining_shares")
    if remaining_shares is None:
        remaining_shares = total_shares
    partial_pnl = safe_number(trade.get("partial_pnl_rp")) or 0.0
    open_pnl, _ = calculate_net_pnl_shares(
        trade["entry_price"],
        exit_price,
        remaining_shares,
        trade["entry_fee_pct"],
        trade["exit_fee_pct"],
    )
    if open_pnl is None:
        return None
    pnl = partial_pnl + open_pnl
    invested = (
        trade["entry_price"] * total_shares
        * (1 + trade["entry_fee_pct"] / 100)
    )
    if invested <= 0 or not math.isfinite(pnl):
        return None
    return pnl, pnl / invested * 100


def auto_update_open_trades(
    current_prices: Mapping,
    *,
    ma8_daily: Mapping | None = None,
    ma8_closes: Mapping | None = None,
    now=None,
    database_file=DATABASE_FILE,
):
    """Apply S1 stop, R1 take profit, and the MA8 Daily trailing stop."""
    timestamp = now or datetime.now().astimezone().isoformat(timespec="seconds")
    normalized_prices = {
        str(ticker).strip().upper(): safe_number(price)
        for ticker, price in current_prices.items()
    }
    normalized_ma8 = {
        str(ticker).strip().upper(): safe_number(value)
        for ticker, value in (ma8_daily or ma8_closes or {}).items()
    }
    connection = get_connection(database_file)
    connection.row_factory = sqlite3.Row
    closed_count = 0
    try:
        ensure_paper_trade_schema(connection)
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        trades = connection.execute(
            "SELECT * FROM paper_trades WHERE status='OPEN'"
        ).fetchall()
        for record in trades:
            trade = _trade_record(record)
            price = normalized_prices.get(trade["ticker"])
            if price is None or price <= 0:
                continue

            ma8 = normalized_ma8.get(trade["ticker"])
            if ma8 is not None:
                connection.execute(
                    "UPDATE paper_trades SET ma8_daily=? WHERE id=? AND status='OPEN'",
                    (ma8, trade["id"]),
                )

            initial_stop = safe_number(
                trade.get("initial_sl_price") or trade["sl_price"]
            )
            if initial_stop is not None and price <= initial_stop:
                status = "SL"
                exit_reason = "INITIAL_SL"
            elif price >= trade["tp_price"]:
                status = "TP"
                exit_reason = "RESISTANCE_1"
            elif ma8 is not None and price < ma8:
                status = "CLOSED"
                exit_reason = "MA8_DAILY_TRAIL"
            else:
                continue

            settlement = trade_pnl_at_price(trade, price)
            if settlement is None:
                continue
            pnl, pnl_pct = settlement
            connection.execute("""
                UPDATE paper_trades SET status=?, exit_time=?, exit_price=?,
                    pnl_rp=?, pnl_pct=?, exit_reason=?, remaining_shares=0
                WHERE id=? AND status='OPEN'
            """, (
                status,
                timestamp,
                price,
                pnl,
                pnl_pct,
                exit_reason,
                trade["id"],
            ))
            closed_count += 1
        connection.commit()
        return closed_count
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def close_paper_trade(trade_id, exit_price, *, now=None, database_file=DATABASE_FILE):
    """Manually close an OPEN paper trade at the supplied market price."""
    price = safe_number(exit_price)
    if price is None or price <= 0:
        raise ValueError("Harga jual harus lebih besar dari nol.")

    connection = get_connection(database_file)
    connection.row_factory = sqlite3.Row
    try:
        ensure_paper_trade_schema(connection)
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        record = connection.execute(
            "SELECT * FROM paper_trades WHERE id=? AND status='OPEN'",
            (int(trade_id),),
        ).fetchone()
        if record is None:
            raise ValueError("Posisi tidak ditemukan atau sudah ditutup.")
        trade = _trade_record(record)
        settlement = trade_pnl_at_price(trade, price)
        if settlement is None:
            raise ValueError("Data biaya atau harga transaksi tidak valid.")
        pnl, pnl_pct = settlement
        connection.execute("""
            UPDATE paper_trades
            SET status='CLOSED', exit_time=?, exit_price=?, pnl_rp=?, pnl_pct=?,
                exit_reason='MANUAL', remaining_shares=0
            WHERE id=? AND status='OPEN'
        """, (
            now or datetime.now().astimezone().isoformat(timespec="seconds"),
            price,
            pnl,
            pnl_pct,
            int(trade_id),
        ))
        connection.commit()
        return pnl, pnl_pct
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
