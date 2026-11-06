import sqlite3

import pandas as pd
import streamlit as st

from core.market_db import MARKET_DB_FILE
from services.dashboard_data import (
    load_latest_scan,
    load_latest_scan_prices,
    load_latest_scan_universe,
)
from services.paper_trading import (
    auto_update_open_trades,
    calculate_position_size,
    close_paper_trade,
    create_paper_trade,
    load_paper_trades,
    passes_sizing_filters,
    trade_pnl_at_price,
)
from services.position_metrics import safe_number
from services.universe_filter import load_universe_snapshot


RISK_PERCENT = 0.3
MAX_ALLOCATION_PERCENT = 20


@st.cache_data(ttl=5, max_entries=4)
def latest_scan():
    return load_latest_scan()


@st.cache_data(ttl=5, max_entries=4)
def latest_scan_universe():
    return load_latest_scan_universe()


@st.cache_data(ttl=300, max_entries=2)
def cached_universe_snapshot(database_path):
    return load_universe_snapshot(database_path)


def _idr(value):
    number = safe_number(value)
    if number is None:
        return "—"
    return f"Rp {number:,.0f}".replace(",", ".")


def _idr_millions(value):
    number = safe_number(value)
    if number is None:
        return "—"
    return f"Rp {number / 1_000_000_000:,.1f} M"


def _row_value(row, *columns):
    for column in columns:
        value = safe_number(row.get(column))
        if value is not None:
            return value
    return None


def _daily_range_pct(row, eod_metrics):
    high = _row_value(row, "DEBUG Daily High", "High", "Daily High")
    low = _row_value(row, "DEBUG Daily Low", "Low", "Daily Low")
    if high is not None and low is not None and low > 0:
        return (high - low) / low * 100
    if eod_metrics.get("range_pct") is not None:
        return safe_number(eod_metrics["range_pct"])
    return _row_value(row, "Range %")


def _candidate_rows(positions, settings, open_trades, universe_snapshot):
    open_tickers = {trade["ticker"] for trade in open_trades}
    capital_in_use = sum(
        (safe_number(trade.get("entry_price")) or 0)
        * (safe_number(trade.get("lots")) or 0)
        * 100
        * (1 + (safe_number(trade.get("entry_fee_pct")) or 0) / 100)
        for trade in open_trades
    )
    available_capital = max(0.0, settings["capital"] - capital_in_use)
    universe_codes = universe_snapshot["universe_codes"]
    daily_metrics = universe_snapshot["daily_metrics"]
    candidates = []

    for _, position in positions.iterrows():
        ticker = str(position.get("Ticker", "")).strip().upper()
        if not ticker:
            continue
        code = universe_codes.get(ticker)
        metrics = daily_metrics.get(ticker, {})
        price = _row_value(position, "Last Price", "Last price", "Close")
        support = _row_value(position, "S1", "Support 1")
        resistance = _row_value(position, "R1", "Resistance 1")
        if (
            price is None or price <= 0
            or support is None or support <= 0
            or resistance is None or resistance <= 0
        ):
            continue

        turnover = _row_value(position, "Value", "Daily Value")
        if turnover is None:
            turnover = _row_value(position, "Value (Bio)")
            if turnover is not None:
                turnover *= 1_000_000_000
        if (
            turnover is None
            and snapshot["source_date"]
            and snapshot["source_date"] == settings.get("trade_date")
        ):
            turnover = safe_number(metrics.get("daily_value"))

        range_pct = _daily_range_pct(position, metrics)
        atr14_pct = safe_number(metrics.get("atr14_pct"))
        if not passes_sizing_filters(
            price,
            support,
            resistance,
            turnover,
            range_pct=range_pct,
            atr14_pct=atr14_pct,
            universe_code=code,
        ):
            continue

        support_distance = (price - support) / price * 100
        resistance_upside = (resistance - price) / price * 100
        stop_loss = support
        size = calculate_position_size(
            price,
            stop_loss,
            settings["capital"],
            RISK_PERCENT,
            MAX_ALLOCATION_PERCENT,
            available_capital,
            settings["buy_fee_pct"],
        )
        candidates.append({
            "Ticker": ticker,
            "Universe": code,
            "Saham": f"{ticker} [{code}]",
            "Last Price": price,
            "S1": support,
            "R1": resistance,
            "Turnover": turnover,
            "Range %": range_pct,
            "ATR %": atr14_pct,
            "Range / ATR %": (
                f"{range_pct:.2f}% / {atr14_pct:.2f}%"
                if range_pct is not None and atr14_pct is not None
                else (
                    f"{range_pct:.2f}% / —"
                    if range_pct is not None
                    else f"— / {atr14_pct:.2f}%"
                    if atr14_pct is not None
                    else "—"
                )
            ),
            "Jarak S1 %": support_distance,
            "Jarak R1 %": resistance_upside,
            "Stop Loss Price": stop_loss,
            "Rekomendasi Lot": size["lots"],
            "Estimasi Modal": size["estimated_capital"],
            "Risk Amount": size["risk_amount"],
            "MA8 Daily": safe_number(metrics.get("ma8_daily")),
            "size": size,
            "already_open": ticker in open_tickers,
        })

    candidates.sort(
        key=lambda item: (
            item["Rekomendasi Lot"] > 0,
            item["Jarak S1 %"],
            item["Jarak R1 %"],
        ),
        reverse=True,
    )
    return candidates


def _status_label(trade):
    status = trade["status"]
    if status == "OPEN":
        return "Terbuka"
    if status == "TP":
        return "TP"
    if status == "SL":
        return "Cutloss"
    if trade.get("exit_reason") == "MA8_DAILY_TRAIL":
        return "Trailing Stop"
    return "Ditutup manual"


def _status_style(value):
    styles = {
        "Terbuka": "background-color: #e8c65c; color: #242424; font-weight: 700;",
        "TP": "background-color: #70b77e; color: #142019; font-weight: 700;",
        "Cutloss": "background-color: #d67676; color: #241515; font-weight: 700;",
        "Trailing Stop": "background-color: #a48ad4; color: #1d1730; font-weight: 700;",
    }
    return styles.get(value, "")


def _universe_style(value):
    code = str(value)
    if "A" in code:
        return "background-color: #a8d5b5; color: #15371f; font-weight: 700;"
    if "B" in code:
        return "background-color: #f0d477; color: #443712; font-weight: 700;"
    return "background-color: #c5ace8; color: #2e1d47; font-weight: 700;"


def _live_pnl(trade, price):
    if price is None:
        return None, None
    result = trade_pnl_at_price(trade, price)
    return result if result is not None else (None, None)


st.title("Robo Trading & Position Sizing")
st.caption(
    "Kandidat berasal dari Top 50 gainer EOD 1M/3M/6M. Simulasi tidak mengirim "
    "order ke broker; posisi aktif dipantau dengan stop S1, target R1, dan MA8 Daily."
)

with st.sidebar:
    st.subheader("Konfigurasi simulasi")
    capital = st.number_input(
        "Modal total (Rp)",
        min_value=1_000_000.0,
        value=100_000_000.0,
        step=10_000_000.0,
        format="%.0f",
    )
    max_positions = st.number_input(
        "Maksimal posisi terbuka", min_value=1, max_value=20, value=8, step=1,
    )
    buy_fee_pct = st.number_input(
        "Fee beli (%)", min_value=0.0, max_value=5.0, value=0.15,
        step=0.01, format="%.2f",
    )
    sell_fee_pct = st.number_input(
        "Fee jual (%)", min_value=0.0, max_value=5.0, value=0.25,
        step=0.01, format="%.2f",
    )
    st.caption(
        f"Risk tetap {RISK_PERCENT:.1f}% modal per transaksi; batas nilai posisi "
        f"{MAX_ALLOCATION_PERCENT}% modal per saham."
    )


@st.fragment(run_every="5s")
def trading_dashboard(capital, max_positions, buy_fee_pct, sell_fee_pct):
    scan = latest_scan()
    universe = latest_scan_universe()
    scan_time = scan.get("scan_time") if scan else None
    snapshot = cached_universe_snapshot(str(MARKET_DB_FILE))
    daily_metrics = snapshot["daily_metrics"]

    current_prices = {
        str(ticker).strip().upper(): safe_number(price)
        for ticker, price in load_latest_scan_prices().items()
        if safe_number(price) is not None
    }
    for _, row in universe.iterrows():
        ticker = str(row.get("Ticker", "")).strip().upper()
        price = _row_value(row, "Last Price", "Last price", "Close")
        if ticker and price is not None and price > 0:
            current_prices.setdefault(ticker, price)
    for ticker, metrics in daily_metrics.items():
        close = safe_number(metrics.get("close"))
        if close is not None and close > 0:
            current_prices.setdefault(ticker, close)

    initial_trades = load_paper_trades()
    initial_open = [trade for trade in initial_trades if trade["status"] == "OPEN"]
    ma8_daily = {
        trade["ticker"]: safe_number(
            daily_metrics.get(trade["ticker"], {}).get("ma8_daily")
        )
        for trade in initial_open
    }
    exit_prices = {
        trade["ticker"]: current_prices[trade["ticker"]]
        for trade in initial_open
        if current_prices.get(trade["ticker"]) is not None
    }
    closed_count = auto_update_open_trades(
        exit_prices,
        ma8_daily=ma8_daily,
    )

    trades = load_paper_trades()
    open_trades = [trade for trade in trades if trade["status"] == "OPEN"]
    closed_trades = [trade for trade in trades if trade["status"] != "OPEN"]
    wins = sum(
        (safe_number(trade.get("pnl_rp")) or 0) > 0
        for trade in closed_trades
    )
    win_rate = wins / len(closed_trades) * 100 if closed_trades else 0
    realized_pnl = sum(safe_number(trade.get("pnl_rp")) or 0 for trade in closed_trades)
    floating = []
    for trade in open_trades:
        pnl, pnl_pct = _live_pnl(trade, current_prices.get(trade["ticker"]))
        if pnl is not None:
            floating.append({**trade, "pnl_rp": pnl, "pnl_pct": pnl_pct})
    floating_pnl = sum(safe_number(trade.get("pnl_rp")) or 0 for trade in floating)
    capital_in_use = sum(
        (safe_number(trade.get("entry_price")) or 0)
        * (safe_number(trade.get("lots")) or 0)
        * 100
        * (1 + (safe_number(trade.get("entry_fee_pct")) or 0) / 100)
        for trade in open_trades
    )

    st.caption(
        f"Scan terakhir: {scan_time or 'belum tersedia'} · "
        f"EOD terakhir: {snapshot['source_date'] or 'belum tersedia'} · "
        f"Modal {_idr(capital)} · Risk {RISK_PERCENT:.1f}% · "
        "Turnover ≥ Rp2,5 miliar · Volatilitas >5%"
    )
    with st.container(horizontal=True):
        st.metric("P/L Realized (net fee)", _idr(realized_pnl), border=True)
        st.metric("P/L Floating (net fee)", _idr(floating_pnl), border=True)
        st.metric("Win rate", f"{win_rate:.1f}%", border=True)
        st.metric(
            "Posisi terbuka",
            f"{len(open_trades)} / {max_positions}",
            f"Modal terpakai {_idr(capital_in_use)}",
            border=True,
        )

    settings = {
        "capital": capital,
        "buy_fee_pct": buy_fee_pct,
        "trade_date": scan.get("trade_date") if scan else None,
    }
    candidates = _candidate_rows(universe, settings, open_trades, snapshot)
    st.subheader("Kandidat entry & position sizing")
    st.caption(
        "Universe adalah gabungan anggota Top 50 gainer: A = 1 bulan, B = 3 bulan, "
        "C = 6 bulan. BUY mensyaratkan jarak S1 0–3%, upside R1 ≥25%, dan "
        "Range harian atau ATR(14) >5%. Stop loss = S1; target = R1."
    )
    if not snapshot["universe_codes"]:
        st.info(
            "Belum ada ranking universe. Isi histori EOD terlebih dahulu dengan "
            "`python scripts/daily_sync.py --history`; ranking 1/3/6 bulan "
            "memerlukan masing-masing 22/64/127 sesi."
        )
    elif not candidates:
        st.info("Belum ada saham yang memenuhi seluruh filter awal dan aturan BUY.")
    else:
        candidate_table = pd.DataFrame([
            {
                "Saham": item["Saham"],
                "Universe": item["Universe"],
                "Turnover": _idr_millions(item["Turnover"]),
                "Range / ATR %": item["Range / ATR %"],
                "Last Price": item["Last Price"],
                "S1": item["S1"],
                "R1": item["R1"],
                "Jarak S1 %": item["Jarak S1 %"],
                "Jarak R1 %": item["Jarak R1 %"],
                "Stop Loss Price": item["Stop Loss Price"],
                "Rekomendasi Lot": item["Rekomendasi Lot"],
                "Estimasi Modal": _idr(item["Estimasi Modal"]),
            }
            for item in candidates
        ])
        styled_table = candidate_table.style.map(_universe_style, subset=["Universe"])
        st.dataframe(
            styled_table,
            hide_index=True,
            width="stretch",
            column_config={
                "Last Price": st.column_config.NumberColumn(format="%.2f"),
                "S1": st.column_config.NumberColumn(format="%.2f"),
                "R1": st.column_config.NumberColumn(format="%.2f"),
                "Jarak S1 %": st.column_config.NumberColumn(format="%.2f%%"),
                "Jarak R1 %": st.column_config.NumberColumn(format="%.2f%%"),
                "Stop Loss Price": st.column_config.NumberColumn(format="%.2f"),
            },
            key="paper_sizing_candidates",
        )
        st.caption(
            "Klik Simulasi Buy untuk membuka posisi. Pembelian maksimum 20% modal "
            "dan sizing memakai risk tetap 0,3% modal."
        )

        for item in candidates:
            disabled = (
                item["already_open"]
                or len(open_trades) >= max_positions
                or item["Rekomendasi Lot"] <= 0
            )
            explanation = (
                "Posisi ticker ini sudah terbuka."
                if item["already_open"]
                else "Batas posisi sudah tercapai."
                if len(open_trades) >= max_positions
                else item["size"]["warning"]
                if item["Rekomendasi Lot"] <= 0
                else ""
            )
            info, action = st.columns([6, 2])
            with info:
                st.caption(
                    f"{item['Saham']} · S1 {_idr(item['S1'])} · R1 {_idr(item['R1'])} · "
                    f"Risk {_idr(item['Risk Amount'])}"
                    + (f" · {explanation}" if explanation else "")
                )
            with action:
                if st.button(
                    "Simulasi Buy",
                    key=f"paper_buy_{item['Ticker']}",
                    disabled=disabled,
                    width="stretch",
                ):
                    try:
                        create_paper_trade(
                            ticker=item["Ticker"],
                            entry_price=item["Last Price"],
                            sl_price=item["Stop Loss Price"],
                            tp_price=item["R1"],
                            lots=item["Rekomendasi Lot"],
                            reason="Universe Top Gainer; risiko 0,3%; SL S1; TP R1; trailing MA8 Daily.",
                            signal_time=scan_time,
                            signal_reason=(
                                f"Universe {item['Universe']}; turnover "
                                f"{_idr(item['Turnover'])}; Range {item['Range %']}; "
                                f"ATR(14) {item['ATR %']}."
                            ),
                            entry_fee_pct=buy_fee_pct,
                            exit_fee_pct=sell_fee_pct,
                            risk_amount=item["Risk Amount"],
                            universe_code=item["Universe"],
                            daily_value=item["Turnover"],
                            ma8_daily=item["MA8 Daily"],
                        )
                    except (ValueError, sqlite3.Error) as exc:
                        st.error(f"Gagal membuat paper trade {item['Ticker']}: {exc}")
                    else:
                        st.success(f"Posisi {item['Saham']} berhasil dibuka.")
                        st.rerun()

    if closed_count:
        st.info(f"{closed_count} posisi ditutup oleh aturan S1, R1, atau MA8 Daily.")
    missing_ma8 = [
        trade["ticker"]
        for trade in open_trades
        if safe_number(daily_metrics.get(trade["ticker"], {}).get("ma8_daily")) is None
    ]
    if missing_ma8:
        st.warning(
            "MA8 Daily belum tersedia untuk: "
            + ", ".join(sorted(missing_ma8))
            + ". Trailing stop menunggu data EOD yang cukup."
        )

    st.subheader("Riwayat transaksi & posisi aktif")
    if not trades:
        st.info("Belum ada transaksi paper trading.")
    else:
        history_rows = []
        for index, trade in enumerate(trades, start=1):
            ticker = trade["ticker"]
            market_price = (
                current_prices.get(ticker) if trade["status"] == "OPEN"
                else safe_number(trade.get("exit_price"))
            )
            pnl, pnl_pct = _live_pnl(trade, market_price)
            if trade["status"] != "OPEN":
                pnl = safe_number(trade.get("pnl_rp"))
                pnl_pct = safe_number(trade.get("pnl_pct"))
            code = trade.get("universe_code") or "—"
            history_rows.append({
                "#": index,
                "Saham & Universe Tag": f"{ticker} [{code}]",
                "Waktu Sinyal": trade.get("signal_time") or "—",
                "Harga Beli": trade["entry_price"],
                "Lot": trade["lots"],
                "MA8 Daily Terkini": (
                    safe_number(daily_metrics.get(ticker, {}).get("ma8_daily"))
                    or safe_number(trade.get("ma8_daily"))
                ),
                "Status": _status_label(trade),
                "P/L (Rp)": _idr(pnl),
                "% Return": pnl_pct,
            })
        history = pd.DataFrame(history_rows)
        st.dataframe(
            history.style.map(_status_style, subset=["Status"]),
            hide_index=True,
            width="stretch",
            column_config={
                "Harga Beli": st.column_config.NumberColumn(format="%.2f"),
                "MA8 Daily Terkini": st.column_config.NumberColumn(format="%.2f"),
                "% Return": st.column_config.NumberColumn(format="%+.2f%%"),
            },
            key="paper_trade_history",
        )

        for trade in open_trades:
            price = current_prices.get(trade["ticker"])
            if st.button(
                f"Tutup {trade['ticker']} secara manual",
                key=f"paper_close_{trade['id']}",
                disabled=price is None,
            ):
                try:
                    close_paper_trade(trade["id"], price)
                except (ValueError, sqlite3.Error) as exc:
                    st.error(f"Gagal menutup {trade['ticker']}: {exc}")
                else:
                    st.success(f"Posisi {trade['ticker']} ditutup.")
                    st.rerun()

    st.subheader("Detail log per saham")
    for ticker in sorted({trade["ticker"] for trade in trades}):
        ticker_trades = [trade for trade in trades if trade["ticker"] == ticker]
        tag = ticker_trades[0].get("universe_code") or "—"
        detail_rows = []
        for trade in ticker_trades:
            exit_price = (
                current_prices.get(ticker) if trade["status"] == "OPEN"
                else safe_number(trade.get("exit_price"))
            )
            pnl, pnl_pct = _live_pnl(trade, exit_price)
            if trade["status"] != "OPEN":
                pnl = safe_number(trade.get("pnl_rp"))
                pnl_pct = safe_number(trade.get("pnl_pct"))
            entry = safe_number(trade.get("entry_price"))
            stop = safe_number(trade.get("initial_sl_price") or trade.get("sl_price"))
            shares = (safe_number(trade.get("lots")) or 0) * 100
            risk = (entry - stop) * shares if entry and stop and entry > stop else None
            multiple = pnl / risk if pnl is not None and risk and risk > 0 else None
            exit_reason = trade.get("exit_reason") or "—"
            if exit_reason == "MA8_DAILY_TRAIL":
                exit_reason = "[Trailing Stop MA8 Daily]"
            detail_rows.append({
                "Waktu Entry": trade["entry_time"],
                "Harga Entry": entry,
                "Waktu Exit": trade.get("exit_time") or "—",
                "Harga Exit": trade.get("exit_price") or "—",
                "Status": _status_label(trade),
                "Alasan Exit": exit_reason,
                "Hasil %": pnl_pct,
                "P/L (Rp)": _idr(pnl),
                "R-multiple": f"{multiple:+.1f}R" if multiple is not None else "—",
            })
        with st.container(border=True):
            st.markdown(f"**{ticker} [{tag}]** · {len(ticker_trades)} transaksi")
            st.dataframe(
                pd.DataFrame(detail_rows),
                hide_index=True,
                width="stretch",
                column_config={
                    "Harga Entry": st.column_config.NumberColumn(format="%.2f"),
                    "Harga Exit": st.column_config.NumberColumn(format="%.2f"),
                    "Hasil %": st.column_config.NumberColumn(format="%+.2f%%"),
                },
                key=f"paper_ticker_detail_{ticker}",
            )

    st.subheader("Laporan performa harian")
    if closed_trades:
        daily_rows = []
        for trade in closed_trades:
            exit_time = pd.to_datetime(trade.get("exit_time"), errors="coerce")
            if not pd.isna(exit_time):
                daily_rows.append({
                    "Tanggal": exit_time.date(),
                    "P/L bersih": safe_number(trade.get("pnl_rp")) or 0,
                    "Menang": (safe_number(trade.get("pnl_rp")) or 0) > 0,
                })
        if daily_rows:
            daily = pd.DataFrame(daily_rows)
            report = daily.groupby("Tanggal", as_index=False).agg(
                **{
                    "Jumlah Trx": ("P/L bersih", "size"),
                    "Win Rate (%)": ("Menang", "mean"),
                    "Total P/L bersih": ("P/L bersih", "sum"),
                }
            ).sort_values("Tanggal", ascending=False)
            report["Win Rate (%)"] *= 100
            report["Total P/L bersih"] = report["Total P/L bersih"].map(_idr)
            st.dataframe(report, hide_index=True, width="stretch")
        else:
            st.info("Waktu penutupan transaksi belum cukup untuk laporan harian.")
    else:
        st.info("Laporan harian tampil setelah ada transaksi yang ditutup.")


trading_dashboard(capital, max_positions, buy_fee_pct, sell_fee_pct)
