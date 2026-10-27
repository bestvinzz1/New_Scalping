from datetime import date

import pandas as pd
import streamlit as st

from services.dashboard_data import load_forward_performance, load_history
from app_pages.style_utils import style_signed_columns


@st.cache_data(ttl=15, max_entries=20)
def history_data():
    return load_history(limit=20000)


@st.cache_data(ttl=15, max_entries=24)
def load_filtered_history(start, end, ticker):
    return load_history(start, end, ticker, limit=20000)


@st.cache_data(ttl=15, max_entries=24)
def load_filtered_forward(start, end, ticker):
    return load_forward_performance(start, end, ticker)


st.title("Performa dan riwayat")
st.caption("Hasil dihitung dari harga entry dan harga exit yang tersimpan; saham terbuka belum dihitung sebagai menang atau kalah.")

all_history = history_data()
if all_history.empty:
    st.info("Belum ada riwayat entry/out di database.")
    st.stop()

entry_dates = pd.to_datetime(all_history["Entry"], errors="coerce").dropna().dt.date
min_date = entry_dates.min() if not entry_dates.empty else date.today()
max_date = entry_dates.max() if not entry_dates.empty else date.today()
tickers = ["Semua"] + sorted(all_history["Ticker"].dropna().astype(str).unique().tolist())

with st.sidebar:
    st.subheader("Filter riwayat")
    date_range = st.date_input(
        "Tanggal entry",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
    )
    ticker_choice = st.selectbox("Ticker", tickers)

if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date = end_date = date_range
ticker = None if ticker_choice == "Semua" else ticker_choice
history = load_filtered_history(start_date, end_date, ticker)

closed = history[history["Return (%)"].notna()].copy()
wins = int((closed["Return (%)"] > 0).sum())
losses = int((closed["Return (%)"] < 0).sum())
win_rate = wins / len(closed) * 100 if not closed.empty else 0.0
avg_return = closed["Return (%)"].mean() if not closed.empty else 0.0
avg_duration = closed["Duration (sec)"].mean() / 60 if not closed.empty else 0.0
open_count = int(history["Exit"].isna().sum())
winning_returns = closed.loc[closed["Return (%)"] > 0, "Return (%)"]
losing_returns = closed.loc[closed["Return (%)"] < 0, "Return (%)"]
avg_win = winning_returns.mean() if not winning_returns.empty else None
avg_loss = abs(losing_returns.mean()) if not losing_returns.empty else None
gross_wins = winning_returns.sum()
gross_losses = abs(losing_returns.sum())
profit_factor = gross_wins / gross_losses if gross_losses else None
payoff_ratio = avg_win / avg_loss if avg_win is not None and avg_loss else None

def _longest_streak(values, target):
    longest = current = 0
    for value in values:
        if target(value):
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


closed = closed.sort_values("Exit")
trade_returns = closed["Return (%)"].fillna(0)
simulated_equity = (1 + trade_returns / 100).cumprod()
drawdown_proxy = ((simulated_equity / simulated_equity.cummax()) - 1) * 100
max_drawdown_proxy = abs(drawdown_proxy.min()) if not drawdown_proxy.empty else 0.0
longest_losing_streak = _longest_streak(
    closed["Return (%)"].tolist(), lambda value: value < 0
)

with st.container(horizontal=True):
    st.metric("Episode tersimpan", len(history), border=True)
    st.metric("Selesai dengan harga", len(closed), border=True)
    st.metric("Win rate", f"{win_rate:.1f}%", f"{wins}/{len(closed)}", border=True)
    st.metric("Rata-rata return", f"{avg_return:+.2f}%", border=True)
    st.metric("Masih terbuka", open_count, border=True)

st.subheader("Statistik record trading")
st.caption("Mengukur episode yang sudah ditutup. Persentase return adalah perubahan harga per episode, belum dikalikan ukuran posisi atau dikurangi biaya.")
with st.container(horizontal=True):
    st.metric("Expectancy rata-rata", f"{avg_return:+.2f}% / episode" if not closed.empty else "—", border=True)
    st.metric("Profit factor", f"{profit_factor:.2f}" if profit_factor is not None else "∞" if wins else "—", border=True)
    st.metric("Rasio rata-rata menang/rugi", f"{payoff_ratio:.2f}" if payoff_ratio is not None else "—", border=True)
    st.metric("Menang / kalah", f"{wins} / {losses}", border=True)
with st.container(horizontal=True):
    st.metric("Rata-rata menang", f"{avg_win:+.2f}%" if avg_win is not None else "—", border=True)
    st.metric("Rata-rata rugi", f"-{avg_loss:.2f}%" if avg_loss is not None else "—", border=True)
    st.metric("Max drawdown proxy", f"-{max_drawdown_proxy:.2f}%" if not closed.empty else "—", border=True)
    st.metric("Losing streak terpanjang", longest_losing_streak, border=True)
st.caption("Drawdown proxy mengurutkan return per episode dan mengasumsikan hasil tiap episode digabung berurutan. Karena posisi bisa tumpang tindih dan ukuran posisi/modal aktual tidak tercatat, angka ini bukan drawdown akun.")

daily = history.copy()
daily["Tanggal entry"] = pd.to_datetime(daily["Entry"], errors="coerce").dt.date
daily["Return (%)"] = pd.to_numeric(daily["Return (%)"], errors="coerce")
daily = daily.dropna(subset=["Tanggal entry"])
daily_history = daily.groupby("Tanggal entry").agg(
    Entries=("Ticker", "size"),
    Closed=("Return (%)", "count"),
    Wins=("Return (%)", lambda values: int((values > 0).sum())),
    Losses=("Return (%)", lambda values: int((values < 0).sum())),
    **{"Average return (%)": ("Return (%)", "mean")},
).reset_index().sort_values("Tanggal entry", ascending=False)
daily_history["Win rate (%)"] = daily_history.apply(
    lambda row: row["Wins"] / row["Closed"] * 100 if row["Closed"] else None,
    axis=1,
)

st.subheader("Historikal harian berdasarkan tanggal entry")
st.caption("Return harian adalah rata-rata return episode dari saham yang entry pada tanggal tersebut; posisi yang belum ditutup belum masuk hitungan return.")
if daily_history.empty:
    st.info("Belum ada data entry untuk diringkas per hari.")
else:
    st.bar_chart(daily_history.sort_values("Tanggal entry"), x="Tanggal entry", y="Average return (%)")
    st.dataframe(
        style_signed_columns(daily_history, ["Average return (%)"]),
        column_config={
            "Tanggal entry": st.column_config.DateColumn(format="YYYY-MM-DD"),
            "Average return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
            "Win rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
        },
        hide_index=True,
    )

if not closed.empty:
    left, right = st.columns(2)
    with left:
        st.subheader("Return per episode")
        st.bar_chart(closed["Outcome"].value_counts().rename_axis("Outcome").to_frame("Jumlah"))
    with right:
        st.subheader("Rata-rata waktu di filter")
        st.metric("Durasi rata-rata", f"{avg_duration:.1f} menit")

with st.expander("Apa arti episode?"):
    st.write("Satu episode adalah satu periode saham berada di filter: dimulai saat NEW_IN atau RE-ENTRY, lalu berakhir saat OUT. Pemindaian berulang selama saham masih aktif tetap bagian dari episode yang sama. Jika saham keluar lalu masuk lagi, itu episode baru.")

st.subheader("Historikal entry dan out")
st.dataframe(
    style_signed_columns(
        history,
        ["Return (%)", "Max favorable (%)", "Max adverse (%)"],
    ),
    column_config={
        "Entry price": st.column_config.NumberColumn(format="%.2f"),
        "Exit price": st.column_config.NumberColumn(format="%.2f"),
        "Entry value (Bio)": st.column_config.NumberColumn(format="%.2f"),
        "Return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
        "Max favorable (%)": st.column_config.NumberColumn(format="%+.2f%%"),
        "Max adverse (%)": st.column_config.NumberColumn(format="%+.2f%%"),
        "Duration (sec)": st.column_config.NumberColumn(format="%.0f"),
    },
    hide_index=True,
)

st.subheader("Performa setelah entry")
forward = load_filtered_forward(start_date, end_date, ticker)
if forward.empty:
    st.info("Belum ada pengukuran harga 1, 5, 10, 15, 30, atau 60 menit. Pengukuran dimulai setelah scanner dijalankan ulang.")
else:
    forward["Win rate (%)"] = forward.apply(
        lambda row: row["Wins"] / row["Measured"] * 100 if row["Measured"] else None,
        axis=1,
    )
    st.dataframe(
        style_signed_columns(forward, ["Average return (%)"]),
        column_config={
            "Average return (%)": st.column_config.NumberColumn(format="%+.2f%%"),
            "Win rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
        },
        hide_index=True,
    )
