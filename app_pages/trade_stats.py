from datetime import date, timedelta

import pandas as pd
import streamlit as st

from app_pages.style_utils import style_signed_columns
from services.dashboard_data import (
    load_buy_sell_history,
    load_screener_episodes,
    summarize_rank_buckets,
)


st.title("Trade Done & Statistik Performa")
st.caption("Pelacakan terpisah untuk hasil transaksi Buy-Sell List dan performa Scalping Filter List.")


def _summary_metrics(df):
    if df.empty:
        return {
            "total": 0,
            "closed": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "avg_return": 0.0,
            "avg_high": 0.0,
            "avg_low": 0.0,
            "avg_dur": 0.0,
            "best": "-",
            "worst": "-",
        }
    closed_df = df[df["Outcome"].isin(["WIN", "LOSS"])]
    total = len(df)
    closed = len(closed_df)
    wins = int((closed_df["Outcome"] == "WIN").sum())
    losses = int((closed_df["Outcome"] == "LOSS").sum())
    win_rate = (wins / closed * 100.0) if closed else 0.0

    rets = closed_df["Return (%)"].dropna()
    avg_return = float(rets.mean()) if not rets.empty else 0.0
    avg_high = float(df["Highest (%)"].dropna().mean()) if not df["Highest (%)"].dropna().empty else 0.0
    avg_low = float(df["Lowest (%)"].dropna().mean()) if not df["Lowest (%)"].dropna().empty else 0.0
    avg_dur = float(df["Durasi (menit)"].dropna().mean()) if not df["Durasi (menit)"].dropna().empty else 0.0

    best = "-"
    worst = "-"
    if not rets.empty:
        b_row = closed_df.loc[rets.idxmax()]
        w_row = closed_df.loc[rets.idxmin()]
        best = f"{b_row['Ticker']} ({b_row['Return (%)']:+.2f}%)"
        worst = f"{w_row['Ticker']} ({w_row['Return (%)']:+.2f}%)"

    return {
        "total": total,
        "closed": closed,
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "avg_return": avg_return,
        "avg_high": avg_high,
        "avg_low": avg_low,
        "avg_dur": avg_dur,
        "best": best,
        "worst": worst,
    }


# --- Filters ---
f1, f2, f3 = st.columns([1, 1, 1])
default_start = date.today() - timedelta(days=7)
start_date = f1.date_input("Dari Tanggal", value=default_start, key="ts_start")
end_date = f2.date_input("Sampai Tanggal", value=date.today(), key="ts_end")
ticker_q = f3.text_input("Filter Ticker (opsional)", placeholder="Semua", key="ts_ticker").strip().upper()

buy_sell_df = load_buy_sell_history(from_date=start_date, to_date=end_date, ticker=ticker_q or None)
filter_df = load_screener_episodes(from_date=start_date, to_date=end_date, ticker=ticker_q or None)

bs_stats = _summary_metrics(buy_sell_df)
fl_stats = _summary_metrics(filter_df)

# --- Side-by-Side Comparison ---
col_bs, col_fl = st.columns(2, gap="medium")

with col_bs:
    st.subheader("Statistik Buy-Sell List")
    m1, m2, m3 = st.columns(3, gap="small")
    m1.metric("Total / Closed", f"{bs_stats['closed']} / {bs_stats['total']}", f"{bs_stats['wins']}W - {bs_stats['losses']}L", border=True)
    m2.metric("Win Rate", f"{bs_stats['win_rate']:.1f}%", f"Avg {bs_stats['avg_return']:+.2f}%", border=True)
    m3.metric("Avg Durasi", f"{bs_stats['avg_dur']:.1f} m", f"High {bs_stats['avg_high']:+.2f}% | Low {bs_stats['avg_low']:+.2f}%", border=True)
    st.caption(f"Best: **{bs_stats['best']}** | Worst: **{bs_stats['worst']}**")

with col_fl:
    st.subheader("Statistik Scalping Filter List")
    m1, m2, m3 = st.columns(3, gap="small")
    m1.metric("Total / Closed", f"{fl_stats['closed']} / {fl_stats['total']}", f"{fl_stats['wins']}W - {fl_stats['losses']}L", border=True)
    m2.metric("Win Rate", f"{fl_stats['win_rate']:.1f}%", f"Avg {fl_stats['avg_return']:+.2f}%", border=True)
    m3.metric("Avg Durasi", f"{fl_stats['avg_dur']:.1f} m", f"High {fl_stats['avg_high']:+.2f}% | Low {fl_stats['avg_low']:+.2f}%", border=True)
    st.caption(f"Best: **{fl_stats['best']}** | Worst: **{fl_stats['worst']}**")

# --- Top Value IHSG Rank Performance Breakdown ---
st.subheader("Performa Berdasarkan Rank Top Value IHSG (Top 10 vs 20 vs 30)")
st.caption("Mengukur kelompok Rank Value IHSG mana yang paling sering menghasilkan hasil positif vs negatif.")
rk_col1, rk_col2 = st.columns(2, gap="medium")

for container, title, src_df, key_suffix in (
    (rk_col1, "Buy-Sell List per Rank IHSG", buy_sell_df, "bs"),
    (rk_col2, "Scalping Filter per Rank IHSG", filter_df, "fl"),
):
    with container:
        st.markdown(f"**{title}**")
        rank_summary = summarize_rank_buckets(src_df)
        non_empty = rank_summary[rank_summary["Closed"] > 0] if not rank_summary.empty else pd.DataFrame()
        if non_empty.empty:
            st.info("Belum ada data trade tertutup yang memiliki Rank IHSG.")
        else:
            best_b = non_empty.loc[non_empty["Total Return (%)"].idxmax()]
            worst_b = non_empty.loc[non_empty["Total Return (%)"].idxmin()]
            st.caption(
                f"Paling Positif: **{best_b['Top Value IHSG']}** "
                f"(Total {best_b['Total Return (%)']:+.2f}%, WR {best_b['Winrate (%)']:.1f}%) | "
                f"Paling Negatif: **{worst_b['Top Value IHSG']}** "
                f"(Total {worst_b['Total Return (%)']:+.2f}%, WR {worst_b['Winrate (%)']:.1f}%)"
            )
            styled_rk = style_signed_columns(rank_summary, ["Avg Return (%)", "Total Return (%)"])
            st.dataframe(
                styled_rk,
                column_config={
                    "Winrate (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Avg Return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                    "Total Return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                    "Profit Factor": st.column_config.NumberColumn(format="%.2f"),
                },
                hide_index=True,
                width="stretch",
                key=f"ts_rank_{key_suffix}",
            )

# --- Tabs for Trade Done & Filter History ---
tab_done, tab_filter, tab_chart = st.tabs([
    f"Trade Done List (Buy-Sell) ({len(buy_sell_df)})",
    f"Scalping Filter History ({len(filter_df)})",
    "Grafik Performa",
])

with tab_done:
    if buy_sell_df.empty:
        st.info("Belum ada riwayat transaksi Buy-Sell pada rentang tanggal ini.")
    else:
        styled_bs = style_signed_columns(buy_sell_df, ["Return (%)", "Highest (%)", "Lowest (%)"])
        st.dataframe(
            styled_bs,
            column_config={
                "Buy Price": st.column_config.NumberColumn(format="%.2f"),
                "Sell Price": st.column_config.NumberColumn(format="%.2f"),
                "Highest": st.column_config.NumberColumn(format="%.2f"),
                "Lowest": st.column_config.NumberColumn(format="%.2f"),
                "Filter Entry": st.column_config.NumberColumn(format="%.2f"),
                "Return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Highest (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Lowest (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Durasi (menit)": st.column_config.NumberColumn(format="%.1f"),
            },
            hide_index=True,
            width="stretch",
            height=520,
            key="ts_buysell_table",
        )

with tab_filter:
    if filter_df.empty:
        st.info("Belum ada riwayat episode Scalping Filter pada rentang tanggal ini.")
    else:
        styled_fl = style_signed_columns(filter_df, ["Return (%)", "Highest (%)", "Lowest (%)"])
        st.dataframe(
            styled_fl,
            column_config={
                "Entry Price": st.column_config.NumberColumn(format="%.2f"),
                "Exit Price": st.column_config.NumberColumn(format="%.2f"),
                "Entry Value (Bio)": st.column_config.NumberColumn(format="%.2f"),
                "Highest": st.column_config.NumberColumn(format="%.2f"),
                "Lowest": st.column_config.NumberColumn(format="%.2f"),
                "Return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Highest (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Lowest (%)": st.column_config.NumberColumn(format="%+.2f%%"),
                "Durasi (menit)": st.column_config.NumberColumn(format="%.1f"),
            },
            hide_index=True,
            width="stretch",
            height=520,
            key="ts_filter_table",
        )

with tab_chart:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Distribusi Alasan Exit (Buy-Sell)**")
        if not buy_sell_df.empty and "Sell Reason" in buy_sell_df.columns:
            counts = buy_sell_df["Sell Reason"].value_counts()
            st.bar_chart(counts)
        else:
            st.caption("Belum ada data Buy-Sell.")
    with c2:
        st.markdown("**Kumulatif Return (%) — Buy-Sell vs Filter**")
        series = {}
        if not buy_sell_df.empty and not buy_sell_df["Return (%)"].dropna().empty:
            series["Buy-Sell (%)"] = buy_sell_df["Return (%)"].dropna().iloc[::-1].cumsum().reset_index(drop=True)
        if not filter_df.empty and not filter_df["Return (%)"].dropna().empty:
            series["Scalping Filter (%)"] = filter_df["Return (%)"].dropna().iloc[::-1].cumsum().reset_index(drop=True)
        if series:
            st.line_chart(pd.DataFrame(series))
        else:
            st.caption("Belum ada data return tertutup.")
