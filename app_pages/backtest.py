from datetime import date, timedelta

import pandas as pd
import streamlit as st

from services.backtest_service import replay_observations
from services.dashboard_data import load_observations, load_snapshot_date_range
from app_pages.style_utils import style_signed_columns


@st.cache_data(ttl=30, max_entries=12)
def observations(start, end):
    return load_observations(start, end)


st.title("Backtest aturan")
st.caption("Replay aturan entry menggunakan snapshot scanner yang disimpan per putaran. Return belum dikurangi fee dan slippage.")

date_min, date_max, scan_count = load_snapshot_date_range()
if not scan_count or not date_min or not date_max:
    st.info(
        "Belum ada snapshot historis. Restart scanner dengan versi terbaru; setiap scan berikutnya akan menyimpan seluruh baris AmiBroker untuk replay."
    )
    st.markdown(
        "Data yang disimpan mencakup waktu scan, ticker, harga, value, range, posisi saham, "
        "composite, Stock75/90/50, ATR, Haka/Haki, EXIT, close=high, status lolos filter, "
        "dan kolom AmiBroker asli. Snapshot lama tidak dapat dibuat ulang dari buffer CSV karena buffer ditimpa setiap scan."
    )
    st.stop()

start_min = date.fromisoformat(date_min)
end_max = date.fromisoformat(date_max)
default_start = max(start_min, end_max - timedelta(days=6))
with st.form("backtest_rules"):
    st.subheader("Rentang data dan aturan entry")
    selected_range = st.date_input(
        "Rentang tanggal",
        value=(default_start, end_max),
        min_value=start_min,
        max_value=end_max,
    )
    range_min = st.slider("Range minimum (%)", 0.0, 20.0, 4.0, 0.5)
    value_morning_bio = st.number_input("Value minimum sesi 1, 09:00–12:00 (miliar Rp)", min_value=0.0, value=5.0, step=0.5)
    value_afternoon_bio = st.number_input("Value minimum sesi 2, 13:00–16:15 (miliar Rp)", min_value=0.0, value=10.0, step=0.5)
    position_low = st.slider("Stock position minimum jika composite < 25 (%)", 0.0, 100.0, 75.0, 1.0)
    position_high = st.slider("Stock position minimum jika composite 25–50 (%)", 0.0, 100.0, 90.0, 1.0)
    run = st.form_submit_button("Jalankan backtest", type="primary", icon=":material/play_arrow:")

if run:
    if isinstance(selected_range, (tuple, list)) and len(selected_range) == 2:
        start_date, end_date = selected_range
    else:
        start_date = end_date = selected_range
    rows = observations(start_date, end_date)
    trades, open_positions = replay_observations(rows, {
        "range_min": range_min,
        "value_morning": value_morning_bio * 1_000_000_000,
        "value_afternoon": value_afternoon_bio * 1_000_000_000,
        "composite_low": 25.0,
        "composite_high": 50.0,
        "position_low": position_low,
        "position_high": position_high,
    })
    st.session_state["backtest_result"] = {
        "trades": trades,
        "open_positions": open_positions,
        "observations": len(rows),
        "date_range": (str(start_date), str(end_date)),
    }

result = st.session_state.get("backtest_result")
if result:
    st.caption(
        f"Snapshot yang dipakai: {result['observations']:,} baris | "
        f"Tanggal: {result['date_range'][0]} sampai {result['date_range'][1]}"
    )
    trades = pd.DataFrame(result["trades"])
    open_positions = pd.DataFrame(result["open_positions"])
    if trades.empty:
        st.info("Tidak ada episode yang selesai pada rentang dan aturan ini.")
    else:
        scored = trades[trades["return_pct"].notna()]
        wins = int((scored["return_pct"] > 0).sum())
        win_rate = wins / len(scored) * 100 if len(scored) else 0.0
        average_return = scored["return_pct"].mean() if len(scored) else 0.0
        with st.container(horizontal=True):
            st.metric("Episode selesai", len(trades), border=True)
            st.metric("Win rate", f"{win_rate:.1f}%", f"{wins}/{len(scored)}", border=True)
            st.metric("Rata-rata return", f"{average_return:+.2f}%", border=True)
            st.metric("Posisi terbuka di akhir", len(open_positions), border=True)

        if not scored.empty:
            equity = (1 + scored.sort_values("exit_time")["return_pct"] / 100).cumprod()
            chart = pd.DataFrame({"Episode": range(1, len(equity) + 1), "Nilai modal (x)": equity.values})
            st.subheader("Simulasi pertumbuhan modal")
            st.line_chart(chart, x="Episode", y="Nilai modal (x)")

        st.subheader("Episode hasil replay")
        display = trades.copy()
        display["entry_time"] = pd.to_datetime(display["entry_time"], errors="coerce")
        display["exit_time"] = pd.to_datetime(display["exit_time"], errors="coerce")
        st.dataframe(
            style_signed_columns(
                display,
                ["return_pct", "max_favorable_pct", "max_adverse_pct"],
            ),
            column_config={
                "entry_price": st.column_config.NumberColumn("Harga entry", format="%.2f"),
                "exit_price": st.column_config.NumberColumn("Harga exit", format="%.2f"),
                "return_pct": st.column_config.NumberColumn("Return (%)", format="%+.2f%%"),
                "max_favorable_pct": st.column_config.NumberColumn("MFE (%)", format="%+.2f%%"),
                "max_adverse_pct": st.column_config.NumberColumn("MAE (%)", format="%+.2f%%"),
                "duration_minutes": st.column_config.NumberColumn("Durasi (menit)", format="%.1f"),
            },
            hide_index=True,
        )
    if not open_positions.empty:
        st.subheader("Posisi simulasi yang masih terbuka")
        st.dataframe(
            style_signed_columns(open_positions, ["unrealized_return_pct"]),
            column_config={
                "entry_price": st.column_config.NumberColumn("Harga entry", format="%.2f"),
                "last_price": st.column_config.NumberColumn("Harga terakhir", format="%.2f"),
                "unrealized_return_pct": st.column_config.NumberColumn("Return berjalan (%)", format="%+.2f%%"),
            },
            hide_index=True,
        )
