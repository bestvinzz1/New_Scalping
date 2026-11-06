import sqlite3
from datetime import datetime

import pandas as pd
import streamlit as st

from core.v3_database import get_v3_connection, initialize_v3_database
from services.scalpingmonitor_v3 import (
    build_candidates,
    cancel_signal,
    load_latest_live_rows,
    load_latest_rankings,
    load_open_positions,
    load_trade_history,
    load_active_signals,
    read_latest_live_snapshot,
    refresh_eod_rankings,
    risk_reward_ratio,
    safe_number,
    simulate_buy,
)
from services.v3_snapshot_observer import (
    V3SnapshotObserver,
    load_settings,
    save_settings,
    snapshot_is_fresh,
)


initialize_v3_database()


@st.cache_resource
def snapshot_observer():
    return V3SnapshotObserver()


@st.cache_data(ttl=5, max_entries=4)
def cached_rankings():
    return load_latest_rankings()


@st.cache_data(ttl=5, max_entries=4)
def cached_live_rows():
    return load_latest_live_rows()


@st.cache_data(ttl=5, max_entries=4)
def cached_open_positions():
    return load_open_positions()


@st.cache_data(ttl=15, max_entries=4)
def cached_history():
    return load_trade_history()


def _idr(value):
    number = safe_number(value)
    if number is None:
        return "—"
    return f"Rp {number:,.0f}".replace(",", ".")


def _pct(value):
    number = safe_number(value)
    return f"{number:.2f}%" if number is not None else "—"


def _light_table(frame):
    return frame.style.set_properties(
        **{
            "background-color": "#ffffff",
            "color": "#1f2937",
            "border-color": "#dce3eb",
        }
    ).set_table_styles(
        [
            {
                "selector": "th",
                "props": [
                    ("background-color", "#eef2f6"),
                    ("color", "#334155"),
                    ("border-color", "#dce3eb"),
                ],
            }
        ],
        overwrite=False,
    )


def _sortable_number_config(frame):
    currency_columns = {
        "Last Price", "S1", "R1", "Daily Value", "Average Daily Value 20D",
        "Entry", "Support1", "Resist1", "Initial SL", "Risk Amount",
        "Position Value", "P/L (Rp)", "Entry Price", "Current Price",
        "MA8 Daily", "Realized P/L", "Unrealized P/L", "Total P/L", "Harga Buy",
        "Harga Sell / Event", "Hasil (Rp)", "Net P/L", "Average P/L",
    }
    percent_columns = {
        "ATR%", "Distance to S1", "Resistance Upside", "Risk%", "% Return",
        "Return%", "Kenaikan %", "Win Rate %",
    }
    integer_columns = {
        "Rank", "#", "Overall Rank", "Lot", "Recommended Lot", "Initial Lot",
        "Remaining Lot", "Daily Volume", "Transactions", "Trades",
    }
    config = {}
    for column in frame.columns:
        if not pd.api.types.is_numeric_dtype(frame[column]):
            continue
        if column in currency_columns:
            number_format = "Rp %,.0f"
        elif column in percent_columns:
            number_format = "%.2f%%"
        elif column == "Risk : Reward ke R1":
            number_format = "1 : %.2f"
        elif column == "R-Multiple":
            number_format = "%.2fR"
        elif column in integer_columns:
            number_format = "%,d"
        elif column in {"MA8", "MA13", "MA20", "MA55"}:
            number_format = "%,.2f"
        else:
            number_format = "%.2f"
        config[column] = st.column_config.NumberColumn(
            format=number_format,
            alignment="right",
        )
    return config


def _show_table(frame):
    st.dataframe(
        _light_table(frame),
        column_config=_sortable_number_config(frame),
        hide_index=True,
        width="stretch",
    )


def _status():
    connection = get_v3_connection()
    try:
        row = connection.execute("SELECT * FROM sm_scanner_status WHERE id=1").fetchone()
        return dict(row) if row else {}
    finally:
        connection.close()


def _read_position_totals(positions, live_rows, history):
    prices = {
        str(row.get("Ticker", "")).upper(): safe_number(
            row.get("Last Price", row.get("Close"))
        )
        for row in live_rows
    }
    realized = sum(
        safe_number(row.get("total_realized_pnl")) or 0 for row in history
    )
    floating = 0.0
    for position in positions:
        price = prices.get(position["ticker"])
        if price is None:
            continue
        remaining = position["remaining_shares"]
        exit_fee = price * remaining * position["exit_fee_pct"] / 100
        floating += (
            (price - position["entry_price"]) * remaining
            - exit_fee
            - position["entry_fee_remaining"]
        )
    return realized, floating


def _rank_table(rankings):
    if not rankings:
        return pd.DataFrame()
    frame = pd.DataFrame(rankings)
    frame = frame.rename(
        columns={
            "rs_rank": "Rank",
            "ticker": "Symbol",
            "universe_code": "Universe",
            "company_name": "Nama Saham",
            "ma8": "MA8",
            "ma13": "MA13",
            "ma20": "MA20",
            "ma55": "MA55",
            "close": "Last Price",
            "atr14_pct": "ATR%",
            "rs1d": "RS1d",
            "rs1w": "RS1w",
            "rs1m": "RS1m",
            "rs3m": "RS3m",
            "rs6m": "RS6m",
            "support1": "S1",
            "resistance1": "R1",
            "weighted_rs_score": "Weighted RS",
            "ihsg_weighted_rs_score": "IHSG RS",
            "rs_difference": "RS Difference",
            "rs_status": "RS Status",
            "daily_value": "Daily Value",
            "average_daily_value_20d": "Average Daily Value 20D",
            "volume": "Daily Volume",
            "daily_range_pct": "Daily Range%",
            "support_source": "Support Source",
        }
    )
    first = [
        "Rank", "Symbol", "Nama Saham", "Universe", "MA8", "MA13", "MA20", "MA55",
        "Last Price", "Average Daily Value 20D", "ATR%", "RS1d", "RS1w", "RS1m", "RS3m", "RS6m",
        "S1", "R1",
    ]
    if "Nama Saham" in frame and not frame["Nama Saham"].map(
        lambda value: isinstance(value, str) and bool(value.strip())
    ).any():
        frame = frame.drop(columns=["Nama Saham"])
    if "Daily Volume" in frame and not frame["Daily Volume"].map(
        lambda value: safe_number(value) is not None
    ).any():
        frame = frame.drop(columns=["Daily Volume"])
    optional = [
        "Weighted RS", "IHSG RS", "RS Difference", "RS Status", "Daily Value",
        "Daily Volume", "Support Source",
    ]
    columns = [column for column in first + optional if column in frame.columns]
    return frame[columns]


def _top_horizon_frame(frame, score_column):
    if score_column not in frame.columns:
        return frame.iloc[0:0].copy()
    ranked = frame.copy()
    ranked[score_column] = pd.to_numeric(ranked[score_column], errors="coerce")
    ranked = ranked.dropna(subset=[score_column]).sort_values(
        [score_column, "Symbol"],
        ascending=[False, True],
        na_position="last",
        kind="stable",
    ).head(50).copy()
    ranked["Rank"] = range(1, len(ranked) + 1)
    return ranked


def _top_overall_outperformers(frame):
    score_column = "RS Difference"
    if score_column not in frame.columns:
        return frame.iloc[0:0].copy()
    ranked = frame.copy()
    ranked[score_column] = pd.to_numeric(ranked[score_column], errors="coerce")
    ranked = ranked[ranked[score_column] > 0].sort_values(
        [score_column, "Symbol"],
        ascending=[False, True],
        na_position="last",
        kind="stable",
    ).head(50).copy()
    ranked["Rank"] = range(1, len(ranked) + 1)
    return ranked


def _setting_form(settings):
    st.subheader("Settings")
    with st.form("v3_settings"):
        capital = st.number_input(
            "Modal total (Rp)", min_value=1_000_000, value=int(settings["capital"]),
            step=10_000_000, format="%d",
        )
        col1, col2, col3 = st.columns(3)
        with col1:
            risk = st.number_input("Risk per trade (%)", min_value=0.01, max_value=0.3,
                                   value=float(settings["risk_pct"]), step=0.01)
            allocation = st.number_input("Maksimal alokasi per saham (%)", min_value=1.0,
                                         max_value=25.0, value=float(settings["allocation_pct"]))
        with col2:
            max_positions = st.number_input("Maksimal posisi aktif", min_value=1, max_value=8,
                                            value=int(settings["max_positions"]))
            partial_r = st.number_input("Trigger partial TP (R)", min_value=3.0, max_value=5.0,
                                        value=float(settings["partial_tp_trigger_r"]), step=1.0)
        with col3:
            buy_fee = st.number_input("Fee beli (%)", min_value=0.0, max_value=5.0,
                                      value=float(settings["buy_fee_pct"]), step=0.01)
            sell_fee = st.number_input("Fee jual (%)", min_value=0.0, max_value=5.0,
                                       value=float(settings["sell_fee_pct"]), step=0.01)
        liquidity = st.number_input("Daily Value minimum (Rp)", min_value=0,
                                    value=int(settings["liquidity_min"]), step=500_000_000)
        volatility = st.number_input("Volatilitas minimum (%)", min_value=0.0, max_value=100.0,
                                     value=float(settings["volatility_min"]), step=0.5)
        interval = st.number_input("Interval pembaca snapshot (detik)", min_value=2, max_value=15,
                                   value=int(settings["scan_interval_seconds"]))
        submitted = st.form_submit_button("Simpan pengaturan")
    if submitted:
        save_settings({
            "capital": capital, "risk_pct": risk, "allocation_pct": allocation,
            "max_positions": max_positions, "buy_fee_pct": buy_fee,
            "sell_fee_pct": sell_fee, "partial_tp_trigger_r": partial_r,
            "liquidity_min": liquidity, "volatility_min": volatility,
            "scan_interval_seconds": interval,
        })
        st.success("Pengaturan V3 tersimpan di database terpisah.")
        st.rerun()


def _candidate_frame(candidates):
    return pd.DataFrame([
        {
            "Symbol": row["ticker"],
            "Universe": row["universe_code"],
            "Overall Rank": row.get("rs_rank"),
            "Weighted RS": row.get("weighted_rs_score"),
            "Entry": safe_number(row.get("entry_price")),
            "Support1": safe_number(row.get("support1")),
            "Resist1": safe_number(row.get("resistance1")),
            "Distance to S1": safe_number(row.get("distance_to_support_pct")),
            "Resistance Upside": safe_number(row.get("resistance_upside_pct")),
            "Initial SL": safe_number(row.get("initial_sl")),
            "Risk : Reward ke R1": safe_number(row.get("risk_reward_ratio")),
            "Risk%": safe_number(row.get("risk_pct")),
            "Risk Amount": safe_number(row.get("risk_amount")),
            "Recommended Lot": row.get("recommended_lots"),
            "Position Value": safe_number(row.get("position_value")),
            "BUY": "READY" if row.get("eligible") else "FILTERED",
        }
        for row in candidates
    ])


def _rank_display_frame(frame):
    display = frame.copy()
    if {"Last Price", "S1", "R1"}.issubset(display.columns):
        ratios = display.apply(
            lambda row: risk_reward_ratio(
                row["Last Price"],
                row["S1"],
                row["R1"],
            ),
            axis=1,
        )
        insert_at = display.columns.get_loc("R1") + 1
        display.insert(
            insert_at,
            "Risk : Reward ke R1",
            pd.to_numeric(ratios, errors="coerce"),
        )
    display = display.drop(
        columns=["Daily Range%", "RS Status"],
        errors="ignore",
    )
    numeric_columns = (
        "Rank", "MA8", "MA13", "MA20", "MA55", "Last Price",
        "Average Daily Value 20D", "ATR%", "RS1d", "RS1w", "RS1m",
        "RS3m", "RS6m", "S1", "R1", "Risk : Reward ke R1",
        "Weighted RS", "IHSG RS", "RS Difference", "Daily Value", "Daily Volume",
    )
    for column in numeric_columns:
        if column in display:
            display[column] = pd.to_numeric(display[column], errors="coerce")
    return display


def _trade_history_frame(history):
    rows = []
    for position in history:
        status = position["status"]
        if status == "CLOSED_SL":
            badge = "[CUT LOSS]"
        elif status == "CLOSED_TRAILING":
            badge = "[TRAILING]"
        elif str(status).startswith("CLOSED"):
            badge = "[CLOSED]"
        elif position.get("partial_taken"):
            badge = "[TARGET] / [TERBUKA]"
        else:
            try:
                entry_time = datetime.fromisoformat(position["entry_time"])
                newly_opened = (
                    datetime.now().astimezone() - entry_time.astimezone()
                ).total_seconds() <= 300
            except (TypeError, ValueError):
                newly_opened = False
            badge = "[BARU BELI] / [TERBUKA]" if newly_opened else "[TERBUKA]"
        pnl = safe_number(position.get("total_realized_pnl")) or 0
        allocation = safe_number(position.get("allocation_value")) or 0
        rows.append({
            "#": position["id"],
            "Saham": position["ticker"],
            "Waktu Sinyal": position.get("signal_time") or position["entry_time"],
            "Eksekusi Beli": position["entry_time"],
            "Lot": position["initial_lots"],
            "Confidence / Score": position.get("weighted_rs_score"),
            "Alasan Sinyal": position.get("entry_reason") or "—",
            "Status Jual / Terbuka": badge,
            "P/L (Rp)": pnl,
            "% Return": pnl / allocation * 100 if allocation else None,
        })
    return pd.DataFrame(rows)


@st.fragment(run_every="5s")
def _overview_panel():
    current_snapshot = read_latest_live_snapshot()
    current_rankings = cached_rankings()
    current_rows = cached_live_rows()
    current_positions = cached_open_positions()
    current_history = cached_history()
    current_settings = load_settings()
    complete = [
        row for row in current_rankings if row.get("data_status") == "COMPLETE"
    ]
    codes = {
        code: sum(code in (row.get("universe_code") or "") for row in current_rankings)
        for code in "ABCDE"
    }
    outperform = sum(
        row.get("rs_status") == "OUTPERFORM" for row in current_rankings
    )
    index_score = next(
        (row.get("ihsg_weighted_rs_score") for row in current_rankings
         if row.get("ihsg_weighted_rs_score") is not None), None
    )
    total_value = sum(
        safe_number(row.get("daily_value")) or 0 for row in current_rankings
    )
    ranges = [safe_number(row.get("daily_range_pct")) for row in current_rankings]
    ranges = [value for value in ranges if value is not None]
    fresh_now = bool(
        current_snapshot and snapshot_is_fresh(current_snapshot["scan_time"])
    )
    with st.container(horizontal=True):
        st.metric(
            "Live feed", "LIVE" if fresh_now else "STALE / OFFLINE", border=True
        )
        st.metric(
            "Scan terakhir",
            current_snapshot["scan_time"] if current_snapshot else "—",
            border=True,
        )
        st.metric("Saham tersaring", len(current_rows), border=True)
        st.metric(
            "Posisi terbuka",
            f"{len(current_positions)} / {int(current_settings['max_positions'])}",
            border=True,
        )
        st.metric(
            "BUY signal aktif", len(load_active_signals()), border=True
        )
    st.subheader("Strategy summary")
    with st.container(horizontal=True):
        st.metric(
            "IHSG Weighted RS",
            "—" if index_score is None else f"{index_score:.3f}",
            border=True,
        )
        st.metric(
            "Saham ranked lengkap",
            f"{len(complete)} / {len(current_rankings)}",
            border=True,
        )
        st.metric("Outperform IHSG", outperform, border=True)
        st.metric("Daily Value universe", _idr(total_value), border=True)
        st.metric(
            "Rata-rata Daily Range",
            _pct(sum(ranges) / len(ranges) if ranges else None),
            border=True,
        )
    realized, floating = _read_position_totals(
        current_positions, current_rows, current_history
    )
    closed = [
        row for row in current_history if str(row["status"]).startswith("CLOSED")
    ]
    pnl_values = [
        safe_number(row.get("total_realized_pnl")) or 0 for row in closed
    ]
    wins = sum(value > 0 for value in pnl_values)
    targets = sum(bool(row.get("partial_taken")) for row in current_history)
    cut_losses = sum(row.get("status") == "CLOSED_SL" for row in current_history)
    with st.container(horizontal=True):
        st.metric("Modal", _idr(current_settings["capital"]), border=True)
        st.metric("P/L realized bersih", _idr(realized), border=True)
        st.metric("P/L floating bersih", _idr(floating), border=True)
        st.metric(
            "Win rate", _pct(wins / len(closed) * 100 if closed else None),
            border=True,
        )
        st.metric("Trade selesai", len(closed), border=True)
        st.metric("Target / Cut Loss", f"{targets} / {cut_losses}", border=True)
        st.metric(
            "Posisi terbuka",
            f"{len(current_positions)} / {int(current_settings['max_positions'])}",
            border=True,
        )
    st.caption(
        f"SL dua tick di bawah S1 · Partial TP {current_settings['partial_tp_trigger_r']:.0f}R "
        "untuk 15% posisi · SL ke break-even · sisa posisi trailing pada Daily Close < MA8."
    )
    st.caption(
        "Universe A/B/C/D/E: "
        + " / ".join(f"{key} {codes[key]}" for key in "ABCDE")
        + " · Top 50 per RS 1 hari / 1 minggu / 1 bulan / 3 bulan / 6 bulan."
    )
    if not complete:
        st.warning(
            "Ranking live belum lengkap. Pastikan snapshot scanner memuat kolom RS "
            "1d/1w/1m/3m/6m dan IHSG; horizon 6 bulan memerlukan 127 bar di AmiBroker."
        )


@st.fragment(run_every="5s")
def _active_positions_panel():
    current_positions = cached_open_positions()
    current_rows = cached_live_rows()
    if not current_positions:
        st.info("Belum ada posisi paper yang aktif.")
        return
    price_by_ticker = {
        str(row.get("Ticker", "")).upper(): safe_number(row.get("Last Price", row.get("Close")))
        for row in current_rows
    }
    records = []
    for position in current_positions:
        price = price_by_ticker.get(position["ticker"])
        remaining = position["remaining_shares"]
        unrealized = (
            (price-position["entry_price"])*remaining
            - price*remaining*position["exit_fee_pct"]/100
            - position["entry_fee_remaining"]
            if price is not None else None
        )
        risk = position["initial_risk_per_share"]
        current_r = (price-position["entry_price"])/risk if price is not None and risk > 0 else None
        records.append({
            "Symbol + Universe": f"{position['ticker']} [{position['universe_code']}]",
            "Entry Date": position["entry_time"],
            "Entry Price": safe_number(position["entry_price"]),
            "Initial SL": safe_number(position["initial_sl"]),
            "Current Price": safe_number(price),
            "MA8 Daily": next((safe_number(row.get("MA8 Daily")) for row in current_rows
                               if row.get("Ticker")==position["ticker"]), None),
            "Initial Lot": position["initial_lots"],
            "Remaining Lot": remaining // 100,
            "Partial TP": "YES" if position["partial_taken"] else "NO",
            "Current R": current_r,
            "Realized P/L": safe_number(position["realized_pnl"]),
            "Unrealized P/L": safe_number(unrealized),
            "Total P/L": position["realized_pnl"] + (unrealized or 0),
            "Return%": (position["realized_pnl"] + (unrealized or 0))
                       / position["allocation_value"] * 100,
            "Status": position["status"],
        })
    _show_table(pd.DataFrame(records))


@st.fragment(run_every="5s")
def _execution_panel():
    current_settings = load_settings()
    current_positions = cached_open_positions()
    current_settings["open_positions"] = current_positions
    current_rankings = cached_rankings()
    current_rows = cached_live_rows()
    current_snapshot = read_latest_live_snapshot()
    current_candidates = build_candidates(
        current_rows, current_rankings, current_settings
    )
    fresh_now = bool(
        current_snapshot and snapshot_is_fresh(current_snapshot["scan_time"])
    )

    st.subheader("Kandidat entry & position sizing")
    ranked_count = sum(
        row.get("data_status") == "COMPLETE" and bool(row.get("universe_code"))
        for row in current_rankings
    )
    with st.container(horizontal=True):
        st.metric("Feed", "LIVE" if fresh_now else "STALE / OFFLINE", border=True)
        st.metric(
            "Scan terakhir",
            current_snapshot["scan_time"] if current_snapshot else "—",
            border=True,
        )
        st.metric("Saham live", len(current_rows), border=True)
        st.metric("Saham ranked", ranked_count, border=True)
    if not fresh_now:
        st.warning("Data scanner stale; execution dinonaktifkan sampai snapshot baru tersedia.")
    ready = [row for row in current_candidates if row.get("eligible")]
    st.metric("BUY memenuhi seluruh filter", len(ready), border=True)
    if ready:
        _show_table(_candidate_frame(ready))
        selected = st.selectbox(
            "Pilih saham untuk konfirmasi",
            [row["ticker"] for row in ready],
            key="v3_selected_candidate",
        )
        item = next(row for row in ready if row["ticker"] == selected)
        st.write(
            f"**{item['ticker']}** · Universe {item['universe_code']} · Rank {item.get('rs_rank')} · "
            f"Weighted RS {item.get('weighted_rs_score'):.3f} · "
            f"RS difference {_pct(item.get('rs_difference'))}"
        )
        st.write(
            f"Entry {_idr(item['entry_price'])} · S1 {_idr(item['support1'])} · "
            f"R1 {_idr(item['resistance1'])} · SL {_idr(item['initial_sl'])} · "
            f"Risk {_pct(item['risk_pct'])} · Upside {_pct(item['resistance_upside_pct'])} · "
            f"{item['recommended_lots']} lot / {_idr(item['position_value'])}"
        )
        confirm = st.checkbox(
            f"Saya konfirmasi simulasi paper BUY {item['ticker']}",
            key=f"v3_confirm_{item['ticker']}",
            disabled=not fresh_now or item.get("already_open", False)
                or item.get("recommended_lots", 0) <= 0
                or len(current_positions) >= int(current_settings["max_positions"]),
        )
        if st.button(
            "Simulasi Buy",
            key=f"v3_buy_{item['ticker']}",
            disabled=not confirm or not fresh_now,
        ):
            try:
                item["signal_time"] = (
                    current_snapshot["scan_time"] if current_snapshot else None
                )
                position_id, lots = simulate_buy(item, current_settings)
                st.success(f"Posisi paper #{position_id} dibuka: {lots} lot {item['ticker']}.")
                st.cache_data.clear()
                st.rerun()
            except (ValueError, sqlite3.Error) as error:
                st.error(f"Paper buy gagal: {error}")
    else:
        st.info(
            f"Tidak ada BUY yang lolos pada scan terakhir. "
            f"{len(current_rows)} saham live dipantau; {ranked_count} masuk ranking."
        )

    signals = load_active_signals()
    if signals:
        with st.expander("BUY signals"):
            for signal in signals:
                signal_col, action_col = st.columns([4, 1])
                with signal_col:
                    st.write(
                        f"{signal['ticker']} · {signal['signal_time']} · "
                        f"Entry {_idr(signal['entry_price'])} · {signal['reason']}"
                    )
                with action_col:
                    if st.button("Batalkan", key=f"v3_cancel_signal_{signal['id']}"):
                        if cancel_signal(signal["id"]):
                            st.success(f"Signal {signal['ticker']} dibatalkan.")
                            st.rerun()


@st.fragment(run_every="5s")
def _watchlist_panel():
    current_rankings = cached_rankings()
    st.subheader("Stock Idea / Watchlist")
    if not current_rankings:
        st.info("Ranking live belum tersedia.")
        return
    frame = _rank_table(current_rankings)
    col1, col2, col3 = st.columns(3)
    with col1:
        selected_codes = st.multiselect("Universe", list("ABCDE"), default=list("ABCDE"))
    with col2:
        query_label = "Cari ticker / nama" if "Nama Saham" in frame.columns else "Cari ticker"
        query = st.text_input(query_label)
    with col3:
        st.caption("Menampilkan maksimum 50 saham per horizon RS.")
    if selected_codes:
        frame = frame[frame["Universe"].fillna("").map(
            lambda code: any(letter in code for letter in selected_codes)
        )]
    if query:
        matches = frame["Symbol"].str.contains(query, case=False, na=False)
        if "Nama Saham" in frame.columns:
            matches |= frame["Nama Saham"].fillna("").str.contains(
                query, case=False, na=False
            )
        frame = frame[matches]
    with st.expander("Filter tambahan dan detail teknikal"):
        min_average_value = st.number_input(
            "Rata-rata Daily Value 20 hari minimum (Rp)",
            min_value=0,
            value=3_000_000_000,
            step=500_000_000,
        )
        min_atr = st.number_input("ATR% minimum", min_value=0.0, value=0.0, step=0.5)
        min_score = st.number_input("Weighted RS minimum", value=0.0, step=0.1)
        rs_filter = st.selectbox(
            "Relatif terhadap IHSG", ["Semua", "Outperform", "Underperform"]
        )
        filtered = frame.copy()
        if "Average Daily Value 20D" in filtered:
            average_value = pd.to_numeric(
                filtered["Average Daily Value 20D"], errors="coerce"
            )
            filtered = filtered[average_value >= min_average_value]
        else:
            filtered = filtered.iloc[0:0]
        if "ATR%" in filtered:
            filtered = filtered[filtered["ATR%"].fillna(0) >= min_atr]
        if "Weighted RS" in filtered:
            filtered = filtered[filtered["Weighted RS"].fillna(float("-inf")) >= min_score]
        if rs_filter != "Semua" and "RS Status" in filtered:
            filtered = filtered[filtered["RS Status"] == rs_filter.upper()]
    if "Average Daily Value 20D" not in frame or not frame[
        "Average Daily Value 20D"
    ].map(lambda value: safe_number(value) is not None).any():
        st.warning(
            "Data rata-rata nilai transaksi 20 hari belum tersedia. "
            "Perbarui dan jalankan ulang exploration AmiBroker agar saham tanpa data likuiditas tidak ditampilkan."
        )
    horizons = [
        ("Top 50 · 1d", "RS1d"),
        ("Top 50 · 1w", "RS1w"),
        ("Top 50 · 1m", "RS1m"),
        ("Top 50 · 3m", "RS3m"),
        ("Top 50 · 6m", "RS6m"),
        ("Overall RS > IHSG", None),
    ]
    horizon_tabs = st.tabs([label for label, _ in horizons])
    for tab, (label, score_column) in zip(horizon_tabs, horizons):
        with tab:
            if score_column is None:
                top = _top_overall_outperformers(filtered)
                st.caption(
                    f"{len(top)} saham · maksimum 50 · RS saham di atas RS IHSG, "
                    "diurutkan berdasarkan selisih overall RS"
                )
            else:
                top = _top_horizon_frame(filtered, score_column)
                st.caption(
                    f"{len(top)} saham · maksimum 50 · diurutkan berdasarkan {score_column}"
                )
            _show_table(_rank_display_frame(top))


st.markdown(
    """
    <style>
    .stApp { background: #ffffff; color: #1f2937; }
    [data-testid="stAppViewContainer"] { background: #ffffff; color: #1f2937; }
    [data-testid="stSidebar"] { background: #f5f7fa; color: #1f2937; }
    [data-testid="stMarkdownContainer"] p,
    [data-testid="stMarkdownContainer"] h1,
    [data-testid="stMarkdownContainer"] h2,
    [data-testid="stMarkdownContainer"] h3,
    [data-testid="stSidebar"] label { color: #1f2937; }
    [data-testid="stCaptionContainer"] { color: #64748b; }
    [data-testid="stHeader"] { background: rgba(255, 255, 255, 0.96); }
    [data-testid="stSidebar"] button,
    [data-testid="stAppViewContainer"] button {
        background: #f1f5f9;
        color: #1f2937;
        border: 1px solid #cbd5e1;
    }
    [data-testid="stMetric"] {
        background: #ffffff;
        border: 1px solid #dce3eb;
        border-radius: 10px;
        padding: 12px;
    }
    [data-testid="stMetricLabel"] { color: #64748b; }
    [data-testid="stMetricValue"] { color: #111827; }
    [data-testid="stTab"] { color: #64748b; }
    [data-testid="stTab"][aria-selected="true"] { color: #2563eb; }
    [data-testid="stAlert"] { border-radius: 8px; }
    [data-testid="stAppViewContainer"] [data-baseweb="select"] > div,
    [data-testid="stAppViewContainer"] input,
    [data-testid="stAppViewContainer"] textarea {
        background-color: #ffffff !important;
        color: #1f2937 !important;
        border-color: #cbd5e1 !important;
    }
    [data-testid="stAppViewContainer"] [data-baseweb="tag"] {
        background-color: #e2e8f0 !important;
        color: #1f2937 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Robo Trading & Position Sizing")
observer = snapshot_observer()
settings = load_settings()
if settings.get("observer_enabled", 1) and not observer.running:
    observer.start(settings["scan_interval_seconds"])
status = _status()
latest_snapshot = read_latest_live_snapshot()
rankings = cached_rankings()
live_rows = cached_live_rows()
positions = cached_open_positions()
history = cached_history()
settings["open_positions"] = positions
candidates = build_candidates(live_rows, rankings, settings)
fresh = bool(latest_snapshot and snapshot_is_fresh(latest_snapshot["scan_time"]))

with st.sidebar:
    st.subheader("Live scanner")
    if observer.running:
        if st.button("Stop observer", width="stretch"):
            observer.stop()
            save_settings({"observer_enabled": 0})
            st.rerun()
    elif st.button("Start observer", width="stretch"):
        save_settings({"observer_enabled": 1})
        observer.start(settings["scan_interval_seconds"])
        st.rerun()
    if st.button("Refresh snapshot sekarang", width="stretch"):
        try:
            observer.refresh_once()
            st.cache_data.clear()
            st.rerun()
        except Exception as error:
            st.error(f"Gagal membaca snapshot scanner: {error}")
    st.caption(f"Status: {'LIVE' if observer.running else 'STOPPED'}")

tabs = st.tabs([
    "Overview", "Stock Idea / Watchlist", "Execution", "Active Positions",
    "Trade History", "Performance & Risk", "Scanner", "Settings",
])

with tabs[0]:
    _overview_panel()

with tabs[1]:
    _watchlist_panel()

with tabs[2]:
    _execution_panel()

with tabs[3]:
    st.subheader("Active positions")
    _active_positions_panel()

with tabs[4]:
    st.subheader("Trade history & journal")
    if history:
        _show_table(_trade_history_frame(history))
        connection = get_v3_connection()
        try:
            transactions = [
                dict(row) for row in connection.execute(
                    """SELECT t.*,p.universe_code,p.entry_time,p.entry_price,
                              p.initial_sl,p.weighted_rs_score,p.ihsg_rs_score,p.rs_difference
                       FROM sm_trade_transactions t JOIN sm_positions p ON p.id=t.position_id
                       ORDER BY t.event_time DESC"""
                )
            ]
        finally:
            connection.close()
        if transactions:
            with st.expander("Detail transaksi per saham"):
                _show_table(pd.DataFrame([
                    {
                        "Ticker": row["ticker"],
                        "Waktu Buy": row["entry_time"],
                        "Harga Buy": safe_number(row["entry_price"]),
                        "Waktu Sell / Event": row["event_time"],
                        "Harga Sell / Event": safe_number(row["price"]),
                        "Kenaikan %": (
                            (row["price"] - row["entry_price"]) / row["entry_price"] * 100
                            if row["entry_price"] else None
                        ),
                        "Hasil (Rp)": safe_number(row.get("pnl")),
                        "R-Multiple": (
                            row["pnl"] / row["risk_amount"]
                            if row.get("pnl") is not None and row.get("risk_amount") else None
                        ),
                        "Event": row["event_type"],
                        "Reason": row["reason"],
                    }
                    for row in transactions
                ]))
    else:
        st.info("Trade log V3 masih kosong.")

with tabs[5]:
    st.subheader("Performance & risk analytics")
    closed = [row for row in history if str(row["status"]).startswith("CLOSED")]
    pnls = [safe_number(row.get("total_realized_pnl")) or 0 for row in closed]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    with st.container(horizontal=True):
        st.metric("Total trades closed", len(closed), border=True)
        st.metric("Win rate", _pct(len(wins)/len(closed)*100 if closed else None), border=True)
        st.metric("Average win", _idr(sum(wins)/len(wins) if wins else None), border=True)
        st.metric("Average loss", _idr(sum(losses)/len(losses) if losses else None), border=True)
        st.metric("Profit factor", f"{gross_profit/gross_loss:.2f}" if gross_loss else "—", border=True)
        st.metric("Expectancy", _idr(sum(pnls)/len(pnls) if pnls else None), border=True)
    st.caption("Profit factor dan win rate dihitung dari transaksi yang sudah ditutup; paper results bukan kinerja broker.")
    if closed:
        daily = {}
        for row in closed:
            day = str(row.get("exit_time") or "")[:10]
            item = daily.setdefault(day, {"count": 0, "wins": 0, "pnl": 0.0, "confidence": []})
            item["count"] += 1
            pnl = safe_number(row.get("total_realized_pnl")) or 0
            item["wins"] += pnl > 0
            item["pnl"] += pnl
            score = safe_number(row.get("weighted_rs_score"))
            if score is not None:
                item["confidence"].append(score)
        st.subheader("Daily performance")
        _show_table(pd.DataFrame([
            {
                "Date": day,
                "Transactions": item["count"],
                "Win Rate %": item["wins"] / item["count"] * 100,
                "Net P/L": item["pnl"],
                "Average Weighted RS score": (
                    sum(item["confidence"]) / len(item["confidence"])
                    if item["confidence"] else None
                ),
            }
            for day, item in sorted(daily.items(), reverse=True)
        ]))
    if closed:
        grouped = {}
        for row in closed:
            code = row["universe_code"]
            grouped.setdefault(code, []).append(safe_number(row.get("total_realized_pnl")) or 0)
        _show_table(pd.DataFrame([
                {"Universe": code,"Trades":len(values),
                 "Win Rate %":sum(value>0 for value in values)/len(values)*100,
                 "Net P/L":sum(values),
                 "Average P/L":sum(values)/len(values)}
                for code,values in sorted(grouped.items())
            ]))
        equity = safe_number(settings.get("capital")) or 1.0
        peak = equity
        max_drawdown = 0.0
        for value in reversed(pnls):
            equity += value
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100)
        avg_r = [
            row["total_realized_pnl"] / row["risk_amount"]
            for row in closed
            if safe_number(row.get("risk_amount")) not in (None, 0)
        ]
        st.caption(
            f"Maximum drawdown (trade-sequence): {max_drawdown:.2f}% · "
            f"Average R: {sum(avg_r)/len(avg_r):.2f}R" if avg_r else
            f"Maximum drawdown (trade-sequence): {max_drawdown:.2f}% · Average R: —"
        )

with tabs[6]:
    st.subheader("Scanner status")
    stale = not fresh
    with st.container(horizontal=True):
        st.metric("AmiBroker snapshot", "CONNECTED" if not stale else "STALE / OFFLINE", border=True)
        st.metric("Snapshot time", latest_snapshot["scan_time"] if latest_snapshot else "—", border=True)
        st.metric("Observer", "RUNNING" if observer.running else "STOPPED", border=True)
        st.metric("Interval", f"{settings['scan_interval_seconds']} s", border=True)
        st.metric("Rows read", len(live_rows), border=True)
        st.metric("Active BUY alerts", sum(row.get("eligible", False) for row in candidates), border=True)
    if status.get("last_error"):
        st.error(f"Observer error: {status['last_error']}")
    st.caption(
        "Scanner V3 hanya mengamati `scan_runs`/`scan_observations` dari main.py. "
        "Tidak ada permintaan COM paralel, auto-buy, atau perubahan pada Telegram."
    )
    if st.button("Refresh EOD RS / Universe"):
        try:
            result = refresh_eod_rankings()
            st.cache_data.clear()
            if result["evaluation_date"] is None:
                st.warning("Tidak ada histori EOD yang tersedia.")
            else:
                st.success(
                    f"Ranking EOD {result['evaluation_date']}: {result['complete']}/"
                    f"{result['rows']} saham lengkap, {result['universe']} masuk universe."
                )
            st.rerun()
        except (sqlite3.Error, OSError, ValueError) as error:
            st.error(f"Gagal menghitung ranking EOD: {error}")

with tabs[7]:
    _setting_form(settings)
    st.caption(
        "Batas tetap: risk per trade ≤0,3%, harga risk ≤3%, alokasi per saham ≤25%, "
        "maksimal 8 posisi. MA hanya data observasi, bukan filter entry."
    )
