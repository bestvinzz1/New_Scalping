from typing import Any

import pandas as pd
import requests
import streamlit as st

from core.market_db import (
    MARKET_DB_FILE,
    get_active_tickers,
    get_market_connection,
    initialize_market_database,
    query_screener_master,
)
from services.fundamental_service import FundamentalService


initialize_market_database()

st.title("Database pasar dan fundamental IDX")
st.caption(f"Database: {MARKET_DB_FILE}")
st.caption(
    "Sumber fundamental: Yahoo Finance. Cakupan mengikuti ticker dalam universe "
    "Yahoo Finance; laporan emiten dapat diambil sekaligus pada tab Sinkronisasi data."
)


def run_query(sql: str, params: tuple[Any, ...] = ()) -> pd.DataFrame:
    conn = get_market_connection()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def format_money(value: Any, currency: Any = "IDR") -> str:
    if value is None or pd.isna(value):
        return "-"
    amount = float(value)
    currency_code = str(currency).upper() if currency and pd.notna(currency) else None
    symbol = {
        "IDR": "Rp",
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
    }.get(currency_code, currency_code or "Mata uang tidak diketahui")
    if abs(amount) >= 1e12:
        return f"{symbol} {amount / 1e12:,.2f} T"
    if abs(amount) >= 1e9:
        return f"{symbol} {amount / 1e9:,.2f} B"
    if currency_code == "USD":
        return f"{symbol}{amount:,.2f}"
    return f"{symbol} {amount:,.2f}"


def format_ratio(value: Any, suffix: str = "x") -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"{float(value):,.2f}{suffix}"


def make_key_value_table(rows: list[tuple[str, str]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["Indikator", "Nilai"])


def format_statement_table(frame: pd.DataFrame) -> pd.DataFrame:
    display = frame.copy()
    if "quarter" in display:
        display["Periode"] = display.apply(
            lambda row: (
                f"Q{int(row['quarter'])} {int(row['period_year'])}"
                if row["quarter"] > 0
                else (
                    f"FY {int(row['period_year'])} (Annualised)"
                    if row.get("is_annualized", 0)
                    else f"FY {int(row['period_year'])}"
                )
            ),
            axis=1,
        )
    else:
        display["Periode"] = display["period_year"].astype(str)

    column_names = {
        "revenue": "Pendapatan",
        "gross_profit": "Laba kotor",
        "operating_profit": "Laba operasi",
        "net_income": "Laba bersih",
        "eps": "EPS",
        "total_assets": "Total aset",
        "total_debt": "Total utang",
        "total_equity": "Ekuitas",
        "operating_cash_flow": "Arus kas operasi",
        "roe": "ROE",
        "roa": "ROA",
        "der": "DER",
        "net_profit_margin": "Margin laba bersih",
        "report_date": "Tanggal laporan",
        "currency": "Mata uang",
    }
    money_columns = {
        "revenue",
        "gross_profit",
        "operating_profit",
        "net_income",
        "total_assets",
        "total_debt",
        "total_equity",
        "operating_cash_flow",
    }
    percent_columns = {"roe", "roa", "net_profit_margin"}

    for column in display.columns:
        if column in money_columns:
            display[column] = [
                format_money(value, currency)
                for value, currency in zip(
                    display[column],
                    display.get("currency", pd.Series(None, index=display.index)),
                )
            ]
        elif column == "eps":
            display[column] = [
                format_money(value, currency)
                for value, currency in zip(
                    display[column],
                    display.get("currency", pd.Series(None, index=display.index)),
                )
            ]
        elif column in percent_columns:
            display[column] = display[column].map(
                lambda value: "-" if pd.isna(value) else f"{float(value):,.2f}%"
            )
        elif column == "der":
            display[column] = display[column].map(format_ratio)

    display = display.rename(columns=column_names)
    ordered_columns = ["Periode"] + [
        label for column, label in column_names.items() if column in frame.columns
    ]
    return display[[column for column in ordered_columns if column in display.columns]]


fundamental_tab, sync_tab, screener_tab, technical_tab = st.tabs(
    ["Fundamental", "Sinkronisasi data", "Screener", "Teknikal EOD"]
)

with fundamental_tab:
    stock_df = run_query(
        """SELECT ticker, company_name, sector, shares_outstanding
           FROM stock_universe
           WHERE is_active = 1
           ORDER BY ticker"""
    )
    if stock_df.empty:
        st.info("Universe saham belum diisi. Impor daftar emiten pada tab Sinkronisasi data.")
    else:
        ticker_options = stock_df["ticker"].tolist()
        selected_ticker = st.selectbox("Pilih emiten", ticker_options)
        stock = stock_df.loc[stock_df["ticker"] == selected_ticker].iloc[0]
        ratios_df = run_query(
            """SELECT * FROM daily_fundamental
               WHERE ticker = ? ORDER BY date DESC LIMIT 1""",
            (selected_ticker,),
        )
        price_df = run_query(
            """SELECT close, date FROM daily_technical
               WHERE ticker = ? ORDER BY date DESC LIMIT 1""",
            (selected_ticker,),
        )
        latest_stmt_df = run_query(
            """SELECT * FROM financial_statements
               WHERE ticker = ? ORDER BY report_date DESC, period_year DESC, quarter DESC
               LIMIT 1""",
            (selected_ticker,),
        )

        company_name = stock["company_name"]
        st.subheader(company_name if pd.notna(company_name) else selected_ticker)
        if pd.notna(stock["sector"]) and stock["sector"]:
            st.caption(str(stock["sector"]))

        if st.button(
            "Ambil laporan keuangan dari Yahoo Finance",
            icon=":material/download:",
            key="sync_selected_stock_statements",
        ):
            service = FundamentalService()
            with st.status(
                f"Mengambil laporan Yahoo Finance untuk {selected_ticker}...",
                expanded=True,
            ) as status:
                annual_result = service.fetch_annual_statements(
                    [selected_ticker],
                )
                quarterly_result = service.fetch_quarterly_statements(
                    [selected_ticker],
                )
                succeeded = (
                    annual_result["success"] and quarterly_result["success"]
                )
                status.update(
                    label=(
                        f"Laporan {selected_ticker} berhasil diperbarui."
                        if succeeded
                        else "Yahoo Finance tidak menyediakan seluruh laporan."
                    ),
                    state="complete" if succeeded else "error",
                )
            if succeeded:
                st.rerun()
            for result in (annual_result, quarterly_result):
                for error in result.get("errors", []):
                    st.error(error)

        if ratios_df.empty:
            ratio = {}
            st.info("Rasio fundamental belum tersinkron untuk emiten ini.")
        else:
            ratio = ratios_df.iloc[0].to_dict()
            st.caption(f"Tanggal data valuasi: {ratio['date']}")

        statements = run_query(
            """SELECT * FROM financial_statements
               WHERE ticker = ? ORDER BY period_year DESC, quarter DESC""",
            (selected_ticker,),
        )
        left, center, right = st.columns([1, 1.5, 1])

        with left:
            with st.container(border=True):
                st.markdown("**Valuasi**")
                st.table(
                    make_key_value_table(
                        [
                            ("Market cap", format_money(ratio.get("market_cap"))),
                            ("P/E (TTM)", format_ratio(ratio.get("pe_ratio"))),
                            ("Forward P/E", format_ratio(ratio.get("forward_pe"))),
                            ("Price / Sales", format_ratio(ratio.get("ps_ratio"))),
                            ("Price / Book", format_ratio(ratio.get("pbv_ratio"))),
                            (
                                "Dividend yield",
                                format_ratio(ratio.get("dividend_yield"), "%"),
                            ),
                        ]
                    ),
                    hide_index=True,
                )
            with st.container(border=True):
                st.markdown("**Per saham**")
                st.table(
                    make_key_value_table(
                        [
                            (
                                "Harga terakhir",
                                format_money(
                                    None if price_df.empty else price_df.iloc[0]["close"]
                                ),
                            ),
                            ("EPS (TTM)", format_money(ratio.get("eps_ttm"))),
                            (
                                "Saham beredar",
                                "-"
                                if pd.isna(stock["shares_outstanding"])
                                else f"{stock['shares_outstanding']:,.0f}",
                            ),
                        ]
                    ),
                    hide_index=True,
                )

        with center:
            with st.container(border=True):
                st.markdown("**Histori laporan keuangan**")
                report_period = st.segmented_control(
                    "Periode laporan",
                    ["Tahunan", "Kuartalan"],
                    default="Tahunan",
                    key="fundamental_report_period",
                )
                if report_period == "Tahunan":
                    history = statements.loc[statements["quarter"] == 0].head(5)
                else:
                    history = statements.loc[statements["quarter"] > 0].head(20)

                if history.empty:
                    st.info("Belum ada histori laporan untuk periode ini.")
                else:
                    history = history.sort_values(["period_year", "quarter"])
                    metric_label = st.segmented_control(
                        "Grafik",
                        ["Laba bersih", "Pendapatan", "EPS"],
                        default="Laba bersih",
                        key="fundamental_history_metric",
                    )
                    metric_field = {
                        "Laba bersih": "net_income",
                        "Pendapatan": "revenue",
                        "EPS": "eps",
                    }[metric_label]
                    chart = history[["period_year", "quarter", metric_field]].dropna(
                        subset=[metric_field]
                    )
                    if not chart.empty:
                        chart = chart.copy()
                        chart["Periode"] = chart.apply(
                            lambda row: (
                                f"Q{int(row['quarter'])} {int(row['period_year'])}"
                                if row["quarter"] > 0
                                else (
                                    f"FY {int(row['period_year'])} (Annualised)"
                                    if row.get("is_annualized", 0)
                                    else f"FY {int(row['period_year'])}"
                                )
                            ),
                            axis=1,
                        )
                        if metric_field != "eps":
                            chart[metric_label] = chart[metric_field] / 1e12
                            st.line_chart(
                                chart,
                                x="Periode",
                                y=metric_label,
                                y_label="Rp triliun",
                            )
                        else:
                            st.line_chart(
                                chart,
                                x="Periode",
                                y=metric_field,
                                y_label="Rp per saham",
                            )
                    else:
                        st.info(f"Data {metric_label.lower()} belum tersedia.")

                    st.dataframe(
                        format_statement_table(history),
                        hide_index=True,
                        width="stretch",
                    )

        with right:
            if latest_stmt_df.empty:
                st.info("Laporan keuangan belum tersedia.")
            else:
                latest = latest_stmt_df.iloc[0]
                period = (
                    f"Q{int(latest['quarter'])} {int(latest['period_year'])}"
                    if latest["quarter"] > 0
                    else (
                        f"FY {int(latest['period_year'])} (Annualised)"
                        if latest.get("is_annualized", 0)
                        else f"FY {int(latest['period_year'])}"
                    )
                )
                st.caption(f"Periode laporan terbaru: {period}")
                with st.container(border=True):
                    st.markdown("**Laporan laba rugi**")
                    st.table(
                        make_key_value_table(
                            [
                                (
                                    "Pendapatan",
                                    format_money(latest["revenue"], latest["currency"]),
                                ),
                                (
                                    "Laba kotor",
                                    format_money(latest["gross_profit"], latest["currency"]),
                                ),
                                (
                                    "Laba operasi",
                                    format_money(
                                        latest["operating_profit"],
                                        latest["currency"],
                                    ),
                                ),
                                (
                                    "Laba bersih",
                                    format_money(latest["net_income"], latest["currency"]),
                                ),
                            ]
                        ),
                        hide_index=True,
                    )
                with st.container(border=True):
                    st.markdown("**Neraca**")
                    st.table(
                        make_key_value_table(
                            [
                                (
                                    "Total aset",
                                    format_money(
                                        latest["total_assets"],
                                        latest["currency"],
                                    ),
                                ),
                                (
                                    "Total utang",
                                    format_money(
                                        latest["total_debt"],
                                        latest["currency"],
                                    ),
                                ),
                                (
                                    "Total ekuitas",
                                    format_money(
                                        latest["total_equity"],
                                        latest["currency"],
                                    ),
                                ),
                            ]
                        ),
                        hide_index=True,
                    )
                with st.container(border=True):
                    st.markdown("**Arus kas**")
                    st.table(
                        make_key_value_table(
                            [
                                (
                                    "Arus kas operasi",
                                    format_money(
                                        latest["operating_cash_flow"],
                                        latest["currency"],
                                    ),
                                )
                            ]
                        ),
                        hide_index=True,
                    )
        if not statements.empty:
            st.caption(
                "Laporan mengikuti periode yang disediakan Yahoo Finance; tidak semua "
                "emiten memiliki histori 5 tahun atau seluruh pos laporan."
            )

with sync_tab:
    st.subheader("Universe Yahoo Finance dan sinkronisasi fundamental")
    active_tickers = get_active_tickers()
    st.metric("Ticker aktif", len(active_tickers))
    st.info(
        "Universe saham diambil dari Yahoo Finance. Memperbarui universe akan mengganti "
        "daftar ticker aktif dengan seluruh saham Indonesia (.JK) yang dikembalikan "
        "screener Yahoo; jumlah dan ketersediaan laporan mengikuti cakupan Yahoo Finance."
    )
    if st.button(
        "Perbarui universe dari Yahoo Finance",
        icon=":material/download:",
    ):
        service = FundamentalService()
        progress_bar = st.progress(0, text="Memuat daftar saham Yahoo Finance...")
        try:
            with st.status(
                "Mengambil daftar saham Indonesia dari Yahoo Finance..."
            ) as status:
                result = service.sync_yahoo_stock_universe(
                    progress_callback=lambda stage, current, total: progress_bar.progress(
                        current / total if total else 1.0,
                        text=f"{stage}: {current:,} / {total:,} ticker",
                    )
                )
                status.update(
                    label="Universe saham Yahoo Finance berhasil diperbarui.",
                    state="complete",
                )
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            st.error(f"Universe Yahoo Finance gagal diperbarui: {exc}")
        else:
            st.success(
                f"{result['saved']:,} ticker dari Yahoo Finance berhasil diimpor."
            )
            st.rerun()

    fetch_quarterly = st.checkbox(
        "Ambil laporan keuangan kuartalan",
        value=True,
        help="FY tahun berjalan juga dibuat sebagai estimasi annualised dari kuartal yang tersedia.",
    )
    fetch_annual = st.checkbox(
        "Ambil laporan tahunan dan FY berjalan annualised",
        value=True,
        help=(
            "Mengambil histori tahunan hingga 5 tahun serta laporan kuartalan yang "
            "dibutuhkan untuk membuat FY tahun berjalan annualised."
        ),
    )
    fetch_ratios = st.checkbox(
        "Perbarui rasio harian juga",
        value=False,
        help="Tidak perlu diaktifkan untuk mengisi laporan keuangan.",
    )
    if st.button(
        "Sinkronkan seluruh ticker aktif",
        type="primary",
        icon=":material/sync:",
        disabled=not active_tickers,
    ):
        service = FundamentalService()
        progress_bar = st.progress(0, text="Menyiapkan sinkronisasi...")

        def update_progress(stage: str, current: int, total: int) -> None:
            fraction = current / total if total else 1.0
            progress_bar.progress(
                fraction,
                text=f"{stage}: {current:,} / {total:,} ticker",
            )

        try:
            with st.status(
                f"Mengambil data untuk {len(active_tickers):,} ticker...",
                expanded=True,
            ) as status:
                result = service.execute_fundamental_pipeline(
                    tickers=active_tickers,
                    fetch_statements=fetch_quarterly,
                    fetch_annual_5y=fetch_annual,
                    progress_callback=update_progress,
                    fetch_ratios=fetch_ratios,
                    max_workers=6,
                )
                if result["success"]:
                    status.update(
                        label="Sinkronisasi selesai tanpa error.",
                        state="complete",
                    )
                else:
                    status.update(
                        label="Sinkronisasi selesai dengan data/error parsial.",
                        state="error",
                    )
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            st.error(f"Sinkronisasi Yahoo Finance gagal: {exc}")
        else:
            if result.get("error"):
                st.error(result["error"])
            else:
                for label, key, saved_key in (
                    ("Rasio harian", "ratios", "saved_fundamental"),
                    ("Laporan kuartalan", "statements", "saved_statements"),
                    ("Laporan tahunan", "annual_5y", "saved_annual_statements"),
                ):
                    stage_result = result.get(key, {})
                    if not stage_result:
                        continue
                    saved_rows = stage_result.get(saved_key, 0)
                    if key == "statements" and stage_result.get("saved_annualized"):
                        saved_rows += stage_result["saved_annualized"]
                    st.write(
                        f"**{label}:** {stage_result.get('succeeded', 0)} dari "
                        f"{stage_result.get('processed', 0)} ticker; "
                        f"{saved_rows} baris disimpan."
                    )
                    if key == "statements" and stage_result.get("saved_annualized"):
                        st.caption(
                            f"Termasuk {stage_result['saved_annualized']:,} baris "
                            f"FY {pd.Timestamp.now().year} annualised."
                        )
                    errors = stage_result.get("errors", [])
                    if errors:
                        with st.expander(f"{len(errors)} ticker tidak berhasil"):
                            st.dataframe(
                                pd.DataFrame({"Error": errors}),
                                hide_index=True,
                                width="stretch",
                            )
                if not result["success"]:
                    st.warning(
                        "Sebagian data tidak tersedia atau permintaan gagal. Rincian "
                        "per ticker tercantum di atas; data yang berhasil tetap disimpan."
                    )

with screener_tab:
    st.subheader("Screener gabungan teknikal dan fundamental")
    col_pe, col_pbv, col_roe, col_trend = st.columns(4)
    pe_max = col_pe.number_input("P/E maksimum", min_value=0.0, value=30.0, step=1.0)
    pbv_max = col_pbv.number_input("PBV maksimum", min_value=0.0, value=3.0, step=0.1)
    min_roe = col_roe.number_input("ROE minimum (%)", value=8.0, step=1.0)
    trend_filter = col_trend.selectbox(
        "Filter tren teknikal",
        ["Semua", "Supertrend bullish", "Di atas MA200"],
    )

    clauses = [
        "(pe_ratio IS NULL OR pe_ratio <= ?)",
        "(pbv_ratio IS NULL OR pbv_ratio <= ?)",
        "(roe IS NULL OR roe >= ?)",
    ]
    params: list[float] = [pe_max, pbv_max, min_roe]
    if trend_filter == "Supertrend bullish":
        clauses.append("supertrend_dir = 1")
    elif trend_filter == "Di atas MA200":
        clauses.append("close > ma200")

    screener_df = query_screener_master(
        where_clause=" AND ".join(clauses),
        params=tuple(params),
    )
    if screener_df.empty:
        st.info("Belum ada data yang memenuhi filter atau database belum terisi.")
    else:
        st.write(f"Ditemukan **{len(screener_df):,}** emiten.")
        display_columns = [
            "ticker",
            "company_name",
            "sector",
            "close",
            "today_pct",
            "ma200",
            "supertrend_dir",
            "pe_ratio",
            "pbv_ratio",
            "dividend_yield",
            "roe",
            "der",
            "net_profit_margin",
        ]
        available_columns = [
            column for column in display_columns if column in screener_df.columns
        ]
        st.dataframe(
            screener_df[available_columns],
            hide_index=True,
            width="stretch",
        )

with technical_tab:
    st.subheader("Indikator teknikal harian dari AmiBroker")
    technical_df = run_query(
        "SELECT * FROM daily_technical ORDER BY date DESC, value DESC LIMIT 100"
    )
    if technical_df.empty:
        st.info(
            "Data teknikal harian belum diimpor dari AmiBroker. Jalankan sinkronisasi "
            "technical setelah sesi perdagangan."
        )
    else:
        st.dataframe(technical_df, hide_index=True, width="stretch")
