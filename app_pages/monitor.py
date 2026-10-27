import pandas as pd
import streamlit as st

from app_pages.style_utils import style_signed_columns
from services.dashboard_data import (
    load_current_positions,
    load_latest_scan,
    load_latest_scan_entries,
    load_recent_notifications,
)
from services.position_metrics import DEFAULT_TABLE_COLUMNS, safe_number


@st.cache_data(ttl=5, max_entries=4)
def current_positions():
    return load_current_positions()


@st.cache_data(ttl=5, max_entries=4)
def latest_scan():
    return load_latest_scan()


def _near_level_style(value):
    distance = safe_number(value)
    if distance is not None and 0 <= distance <= 5:
        return "background-color: #fef08a; color: #713f12; font-weight: 700;"
    return ""


def _render_position_summary(positions):
    active_count = len(positions)
    entry_returns = (
        positions["Return since entry (%)"].dropna()
        if active_count else pd.Series(dtype=float)
    )
    above_entry_count = int((entry_returns > 0).sum())
    below_entry_count = int((entry_returns < 0).sum())
    st.caption("Ringkasan posisi")
    summary = st.columns(3, gap="small")
    summary[0].metric("Jumlah total", active_count, border=True)
    summary[1].metric("Di atas harga entry", above_entry_count, border=True)
    summary[2].metric("Di bawah harga entry", below_entry_count, border=True)


st.title("Monitor live")
st.caption("Daftar posisi dan notifikasi diperbarui dari state scanner SQLite.")


@st.fragment(run_every="5s")
def live_monitor():
    positions, state_updated_at = current_positions()
    scan = latest_scan()

    st.subheader("Notifikasi terbaru")
    recent_notifications = load_recent_notifications()
    if recent_notifications:
        notifications = pd.DataFrame(recent_notifications).rename(columns={
            "event_time": "Waktu",
            "ticker": "Saham",
            "event_type": "Notifikasi",
            "price": "Harga",
        })
        notifications["Notifikasi"] = notifications["Notifikasi"].replace({
            "NEW_IN": "Entry baru",
            "RE_ENTRY": "Re-entry",
        })
        st.dataframe(
            notifications[["Waktu", "Saham", "Notifikasi", "Harga"]],
            column_config={"Harga": st.column_config.NumberColumn(format="%.2f")},
            hide_index=True,
            height=260,
            key="recent_notifications_table",
        )
    else:
        st.caption("Belum ada notifikasi C==H atau entry baru yang tersimpan.")

    if not scan:
        st.info("Belum ada snapshot scan. Jalankan scanner agar data terbaru mulai tersimpan.")
    elif state_updated_at:
        st.caption(f"State terakhir disimpan: {state_updated_at}")

    st.subheader("Saham dalam filter saat ini")
    if positions.empty:
        st.info("Belum ada saham aktif di filter.")
        _render_position_summary(positions)
        return

    table_data = positions.rename(columns={
        "Distance to support (%)": "% To Support",
        "Last price": "Last Price",
        "Distance to resistance (%)": "% To Resist",
    }).copy()
    latest_entries = load_latest_scan_entries()
    table_data.insert(
        0,
        "Sinyal masuk",
        table_data["Ticker"].map({
            ticker: "ENTRY BARU" if event_type == "NEW_IN" else "RE-ENTRY"
            for ticker, event_type in latest_entries.items()
        }).fillna(""),
    )

    # Keep the proven monitor table layout fixed; ATR metrics live on the
    # separate Technical Levels page.
    visible_columns = [column for column in DEFAULT_TABLE_COLUMNS if column in table_data]
    shown = table_data.loc[:, visible_columns]
    styled = style_signed_columns(
        shown,
        ["Return since entry (%)", "Today (%)"],
    )
    near_columns = [column for column in ("% To Support", "% To Resist") if column in shown]
    if near_columns:
        styled = styled.map(_near_level_style, subset=near_columns)

    column_config = {
        "Sinyal masuk": st.column_config.TextColumn("Sinyal masuk", pinned=True),
        "Ticker": st.column_config.TextColumn("Ticker", pinned=True),
        "Entry price": st.column_config.NumberColumn("Entry Price", format="%.2f"),
        "Last Price": st.column_config.NumberColumn("Last Price", format="%.2f"),
        "Return since entry (%)": st.column_config.NumberColumn("Return Since Entry (%)", format="%+.2f%%"),
        "Today (%)": st.column_config.NumberColumn("Today (%)", format="%+.2f%%"),
        "% To Support": st.column_config.NumberColumn("% To Support", format="%+.2f%%"),
        "% To Resist": st.column_config.NumberColumn("% To Resist", format="%+.2f%%"),
        "Stock position (%)": st.column_config.NumberColumn("Stock Position (%)", format="%.2f%%"),
        "Composite (%)": st.column_config.NumberColumn("Composite (%)", format="%.2f%%"),
        "Value (Bio)": st.column_config.NumberColumn("Value (Bio)", format="%.2f"),
    }
    for column in ("Support 1", "Support 2", "Resistance 1", "Resistance 2"):
        column_config[column] = st.column_config.NumberColumn(format="%.2f")

    st.dataframe(
        styled,
        column_config={key: value for key, value in column_config.items() if key in visible_columns},
        hide_index=True,
        height=1000,
        width="stretch",
        key="position_monitor_default_table_v1",
    )
    st.caption(
        "Jarak support/resistance memakai level scanner yang tersedia. "
        "Warna kuning menandai jarak 0–5%."
    )

    if scan:
        st.caption(
            f"Snapshot terakhir: {scan['today_row_count']} saham hari ini, "
            f"{scan['candidate_count']} kandidat, {scan['active_count']} aktif, "
            f"{scan['entry_count']} entry, {scan['exit_count']} exit."
        )

    _render_position_summary(positions)


live_monitor()
