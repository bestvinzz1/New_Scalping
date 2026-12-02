from datetime import datetime

import pandas as pd
import streamlit as st

from app_pages.style_utils import style_signed_columns
from services.dashboard_data import (
    load_current_buy_list,
    load_current_positions,
    load_haka_haki_events,
    load_latest_scan,
    load_latest_scan_entries,
    load_recent_notifications,
)
from services.scalping_rules import safe_number


st.title("Live Terminal — Watchlist & Buy List")
st.caption("Pantauan real-time Scalping Filter List, area BOW/BUY, serta posisi Buy List aktif.")


def _status_badge_style(value):
    text = str(value or "").upper()
    if text == "BUY":
        return "background-color: #dcfce7; color: #166534; font-weight: 700;"
    if text == "BOW":
        return "background-color: #dbeafe; color: #1e40af; font-weight: 700;"
    if "SL" in text:
        return "background-color: #fee2e2; color: #991b1b; font-weight: 700;"
    if "TRAILING" in text or "WARNING" in text:
        return "background-color: #fef3c7; color: #92400e; font-weight: 700;"
    if text == "OK":
        return "background-color: #f1f5f9; color: #334155;"
    return ""


def _duration_minutes(iso_time):
    if not iso_time:
        return None
    try:
        dt = datetime.fromisoformat(str(iso_time))
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        return round(max(0.0, (now - dt).total_seconds() / 60.0), 1)
    except ValueError:
        return None


@st.fragment(run_every="5s")
def render_live_terminal():
    positions, state_updated_at = load_current_positions()
    buy_list_df, _ = load_current_buy_list()
    scan = load_latest_scan()
    latest_entries = load_latest_scan_entries()

    # --- Top KPI Row ---
    k1, k2, k3, k4 = st.columns(4, gap="small")
    watchlist_count = len(positions)
    buy_count = len(buy_list_df)
    ready_buy_count = (
        int((positions["BUY"] == "BUY").sum())
        if not positions.empty and "BUY" in positions.columns
        else 0
    )
    avg_buy_ret = (
        float(buy_list_df["Return since buy (%)"].dropna().mean())
        if not buy_list_df.empty and not buy_list_df["Return since buy (%)"].dropna().empty
        else 0.0
    )
    comp_pct = (
        float(positions["Composite (%)"].dropna().iloc[0])
        if not positions.empty and "Composite (%)" in positions.columns and not positions["Composite (%)"].dropna().empty
        else None
    )

    k1.metric("Watchlist (Filter)", watchlist_count, f"{ready_buy_count} siap BUY", border=True)
    k2.metric("Buy List Aktif", buy_count, f"Avg P/L {avg_buy_ret:+.2f}%", border=True)
    k3.metric(
        "Posisi IHSG (Composite)",
        f"{comp_pct:.1f}%" if comp_pct is not None else "—",
        "Dynamic ATR aktif",
        border=True,
    )
    k4.metric(
        "Update Terakhir",
        state_updated_at[11:19] if state_updated_at and len(state_updated_at) >= 19 else "—",
        f"Scan #{scan['id']}" if scan else "Belum ada scan",
        border=True,
    )

    # --- Tabs: Watchlist, Buy List, Haka/Haki, Notifikasi ---
    tab_watch, tab_buy, tab_haka, tab_notif = st.tabs([
        f"Watchlist Filter ({watchlist_count})",
        f"Buy List Aktif ({buy_count})",
        "Haka/Haki Monitor",
        "Notifikasi Terbaru",
    ])

    with tab_watch:
        c_search, c_filter = st.columns([2, 1])
        search_q = c_search.text_input("Cari Ticker", placeholder="Contoh: BDMN, UNVR...", key="lt_watch_search").strip().upper()
        status_filter = c_filter.selectbox("Filter Status BUY", ["Semua", "BUY", "BOW", "WAIT"], key="lt_watch_status")

        if positions.empty:
            st.info("Belum ada saham aktif di Scalping Filter List.")
        else:
            df = positions.rename(columns={
                "Distance to support (%)": "% To Support",
                "Last price": "Last Price",
                "Distance to resistance (%)": "% To Resist",
            }).copy()
            df.insert(
                0,
                "Sinyal",
                df["Ticker"].map({
                    t: "ENTRY BARU" if ev == "NEW_IN" else "RE-ENTRY"
                    for t, ev in latest_entries.items()
                }).fillna(""),
            )
            df["Durasi (m)"] = df["Entry time"].map(_duration_minutes)

            if search_q:
                df = df[df["Ticker"].str.contains(search_q, na=False)]
            if status_filter != "Semua" and "BUY" in df.columns:
                df = df[df["BUY"] == status_filter]

            cols = [
                c for c in [
                    "Sinyal", "Ticker", "Entry price", "Avg Price", "BOW", "BUY", "Rank",
                    "Last Price", "Return since entry (%)", "Today (%)", "STK(ATR)", "CMP(ATR)", "Warning",
                    "Value (Bio)", "Val / 13D (x)", "Val 15m (%)", "Haka/Haki (%)", "Delta Haka 15m", "Haka Signal",
                    "Stock position (%)", "Composite (%)",
                    "Support 1", "% To Support", "Resistance 1", "% To Resist", "Durasi (m)",
                ] if c in df.columns
            ]
            shown = df.loc[:, cols]
            styled = style_signed_columns(shown, [c for c in ("Return since entry (%)", "Today (%)") if c in shown])
            badge_cols = [c for c in ("BUY", "Warning") if c in shown]
            if badge_cols:
                styled = styled.map(_status_badge_style, subset=badge_cols)

            st.dataframe(
                styled,
                column_config={
                    "Sinyal": st.column_config.TextColumn("Sinyal", pinned=True),
                    "Ticker": st.column_config.TextColumn("Ticker", pinned=True),
                    "Entry price": st.column_config.NumberColumn("Entry", format="%.2f"),
                    "Last Price": st.column_config.NumberColumn("Last", format="%.2f"),
                    "Return since entry (%)": st.column_config.NumberColumn("Return", format="%+.2f%%"),
                    "Today (%)": st.column_config.NumberColumn("Today", format="%+.2f%%"),
                    "Avg Price": st.column_config.NumberColumn("Avg Price", format="%.2f"),
                    "STK(ATR)": st.column_config.NumberColumn("STK(ATR)", format="%.2fx"),
                    "CMP(ATR)": st.column_config.NumberColumn("CMP(ATR)", format="%.2fx"),
                    "BUY": st.column_config.TextColumn("Status"),
                    "Rank": st.column_config.NumberColumn("Rank", format="#%d"),
                    "Value (Bio)": st.column_config.NumberColumn("Value (B)", format="%.2f"),
                    "Val / 13D (x)": st.column_config.NumberColumn("Val/13D", format="%.2fx"),
                    "Val 15m (%)": st.column_config.NumberColumn("Val 15m", format="%.1f%%"),
                    "Haka/Haki (%)": st.column_config.NumberColumn("Haka/Haki", format="%.1f%%"),
                    "Delta Haka 15m": st.column_config.NumberColumn("ΔHaka 15m", format="%+.1f%%"),
                    "Haka Signal": st.column_config.TextColumn("Haka Sinyal"),
                    "Stock position (%)": st.column_config.NumberColumn("Stock Pos", format="%.1f%%"),
                    "Composite (%)": st.column_config.NumberColumn("Comp", format="%.1f%%"),
                    "Support 1": st.column_config.NumberColumn("S1", format="%.0f"),
                    "Resistance 1": st.column_config.NumberColumn("R1", format="%.0f"),
                    "% To Support": st.column_config.NumberColumn("To S1", format="%+.1f%%"),
                    "% To Resist": st.column_config.NumberColumn("To R1", format="%+.1f%%"),
                    "Durasi (m)": st.column_config.NumberColumn("Durasi (m)", format="%.1f"),
                },
                hide_index=True,
                width="stretch",
                height=560,
                key="lt_watchlist_table",
            )

    with tab_buy:
        if buy_list_df.empty:
            st.info("Belum ada posisi aktif di Buy List. Saham masuk Buy List otomatis saat harga berada di area Avg Price + 3 tick (maks +2%).")
        else:
            bdf = buy_list_df.copy()
            bdf["Durasi (m)"] = bdf["Buy time"].map(_duration_minutes)
            styled_buy = style_signed_columns(bdf, ["Return since buy (%)"])
            if "Warning" in bdf.columns:
                styled_buy = styled_buy.map(_status_badge_style, subset=["Warning"])

            st.dataframe(
                styled_buy,
                column_config={
                    "Ticker": st.column_config.TextColumn("Ticker", pinned=True),
                    "Buy price": st.column_config.NumberColumn("Entry", format="%.2f"),
                    "Highest": st.column_config.NumberColumn("Highest", format="%.2f"),
                    "Lowest": st.column_config.NumberColumn("Lowest", format="%.2f"),
                    "Last Price": st.column_config.NumberColumn("Last Price", format="%.2f"),
                    "Return since buy (%)": st.column_config.NumberColumn("Return", format="%+.2f%%"),
                    "Avg Price": st.column_config.NumberColumn("Avg Price", format="%.2f"),
                    "SL (-3%)": st.column_config.NumberColumn("SL (-3%)", format="%.0f"),
                    "Warning Sell (1/3)": st.column_config.NumberColumn("Warning (1/3)", format="%.0f"),
                    "Trailing Sell (1/2)": st.column_config.NumberColumn("Trailing (1/2)", format="%.0f"),
                    "Durasi (m)": st.column_config.NumberColumn("Durasi (m)", format="%.1f"),
                },
                hide_index=True,
                width="stretch",
                height=480,
                key="lt_buylist_table",
            )
            st.caption("Trailing & Warning Sell hanya aktif setelah harga bergerak minimal +5% dari Entry (Buy Price) dengan lantai Breakeven 0%. Selain itu, Stoploss (-3%) dan auto-sell HAKI Spike tetap aktif.")

    with tab_haka:
        st.caption("Observasi lonjakan Value 15 menit (>= 10% dari Avg Value 30D & >= Rp 1M) beserta perubahan Haka/Haki %.")
        if not positions.empty and "Val 15m (%)" in positions.columns:
            live_haka_cols = [
                c for c in ["Ticker", "Last price", "Value (Bio)", "Val 15m (%)", "Haka/Haki (%)", "Delta Haka 15m", "Haka Signal"]
                if c in positions.columns
            ]
            st.markdown("**Data Live Watchlist (Rolling 15m)**")
            st.dataframe(
                positions.loc[:, live_haka_cols].rename(columns={"Last price": "Last Price"}),
                column_config={
                    "Last Price": st.column_config.NumberColumn(format="%.2f"),
                    "Value (Bio)": st.column_config.NumberColumn("Value (B)", format="%.2f"),
                    "Val 15m (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Haka/Haki (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Delta Haka 15m": st.column_config.NumberColumn("ΔHaka 15m", format="%+.1f%%"),
                },
                hide_index=True,
                width="stretch",
                height=260,
                key="lt_haka_live_table",
            )

        st.markdown("**Riwayat Event Spike (HAKA / HAKI)**")
        haka_events_df = load_haka_haki_events(limit=150)
        if haka_events_df.empty:
            st.info("Belum ada event HAKA/HAKI Spike yang tercatat.")
        else:
            st.dataframe(
                haka_events_df,
                column_config={
                    "Harga": st.column_config.NumberColumn(format="%.2f"),
                    "Val 15m (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "ΔValue 15m (B)": st.column_config.NumberColumn(format="%.2f"),
                    "Haka Now (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Haka Prev (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "ΔHaka 15m (%)": st.column_config.NumberColumn(format="%+.1f%%"),
                },
                hide_index=True,
                width="stretch",
                height=360,
                key="lt_haka_events_table",
            )

    with tab_notif:
        notifs = load_recent_notifications(limit=50)
        if not notifs:
            st.caption("Belum ada notifikasi terbaru.")
        else:
            ndf = pd.DataFrame(notifs).rename(columns={
                "event_time": "Waktu",
                "ticker": "Ticker",
                "event_type": "Event",
                "price": "Harga",
            })
            st.dataframe(
                ndf[["Waktu", "Ticker", "Event", "Harga"]],
                column_config={"Harga": st.column_config.NumberColumn(format="%.2f")},
                hide_index=True,
                width="stretch",
                height=420,
                key="lt_notif_table",
            )


render_live_terminal()
