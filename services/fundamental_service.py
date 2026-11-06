import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Callable, List, Dict, Any, Optional
import requests
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

from core.market_db import (
    get_market_connection,
    initialize_market_database,
    get_active_tickers,
    upsert_daily_fundamental,
    upsert_financial_statements,
    upsert_stock_universe,
)

class FundamentalService:
    """
    Service untuk mengambil universe dan data fundamental emiten IDX dari Yahoo Finance.
    """

    def __init__(self, headers: Optional[Dict[str, str]] = None):
        self.headers = headers or {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }

    def _ensure_jk_suffix(self, ticker: str) -> str:
        ticker = self._normalize_ticker(ticker)
        if not ticker.endswith(".JK"):
            return f"{ticker}.JK"
        return ticker

    @staticmethod
    def _normalize_ticker(ticker: str) -> str:
        ticker = ticker.strip().upper()
        return ticker[:-3] if ticker.endswith(".JK") else ticker

    @staticmethod
    def _report_progress(
        callback: Optional[Callable[[str, int, int], None]],
        stage: str,
        current: int,
        total: int,
    ) -> None:
        if callback is not None:
            callback(stage, current, total)

    def fetch_yahoo_stock_universe(
        self,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover all Indonesian equities currently returned by Yahoo Finance."""
        session = requests.Session()
        session.headers.update(self.headers)
        session.headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": "https://finance.yahoo.com",
                "Referer": "https://finance.yahoo.com/markets/stocks/",
            }
        )
        session.get("https://fc.yahoo.com", timeout=15)
        crumb_response = session.get(
            "https://query1.finance.yahoo.com/v1/test/getcrumb",
            timeout=15,
        )
        crumb_response.raise_for_status()
        crumb = crumb_response.text.strip()
        if not crumb:
            raise RuntimeError("Yahoo Finance tidak memberikan token screener.")

        url = "https://query1.finance.yahoo.com/v1/finance/screener"
        size = 250
        rows_by_ticker: Dict[str, Dict[str, Any]] = {}
        total = None
        offset = 0

        while total is None or offset < total:
            payload = {
                "offset": offset,
                "size": size,
                "sortField": "ticker",
                "sortType": "ASC",
                "quoteType": "EQUITY",
                "query": {
                    "operator": "AND",
                    "operands": [{"operator": "EQ", "operands": ["region", "id"]}],
                },
            }
            response = session.post(
                url,
                params={
                    "formatted": "false",
                    "lang": "en-US",
                    "region": "US",
                    "crumb": crumb,
                },
                json=payload,
                timeout=30,
            )
            response.raise_for_status()
            finance = response.json().get("finance", {})
            result = finance.get("result") or []
            if not result:
                error = finance.get("error")
                description = error.get("description") if error else "hasil kosong"
                raise RuntimeError(
                    f"Yahoo Finance screener gagal mengambil universe: {description}"
                )

            page = result[0]
            total = int(page.get("total", 0))
            quotes = page.get("quotes", [])
            for quote in quotes:
                symbol = quote.get("symbol", "")
                if not symbol.endswith(".JK"):
                    continue
                ticker = self._normalize_ticker(symbol)
                rows_by_ticker[ticker] = {
                    "ticker": ticker,
                    "company_name": quote.get("longName") or quote.get("shortName"),
                    "sector": quote.get("sector"),
                    "subsector": quote.get("industry"),
                    "shares_outstanding": quote.get("sharesOutstanding"),
                    "is_active": 1,
                }

            offset += len(quotes)
            self._report_progress(
                progress_callback,
                "Universe Yahoo Finance",
                min(offset, total),
                total,
            )
            if not quotes:
                break

        if not rows_by_ticker:
            raise RuntimeError(
                "Yahoo Finance tidak mengembalikan ticker saham Indonesia."
            )
        return list(rows_by_ticker.values())

    def sync_yahoo_stock_universe(
        self,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> Dict[str, Any]:
        rows = self.fetch_yahoo_stock_universe(progress_callback=progress_callback)
        saved = upsert_stock_universe(rows, replace=True)
        return {"success": True, "tickers": len(rows), "saved": saved}

    @staticmethod
    def _annualize_current_year_rows(
        quarterly_rows: List[Dict[str, Any]],
        year: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Project the current year's quarterly flows to a four-quarter FY estimate."""
        current_year = year or datetime.now().year
        fields = (
            "revenue",
            "gross_profit",
            "operating_profit",
            "net_income",
            "operating_cash_flow",
            "eps",
        )
        balance_fields = ("total_assets", "total_debt", "total_equity")
        by_ticker: Dict[str, List[Dict[str, Any]]] = {}
        for row in quarterly_rows:
            if row["period_year"] == current_year and 1 <= row["quarter"] <= 4:
                by_ticker.setdefault(row["ticker"], []).append(row)

        annualized_rows = []
        for ticker, rows in by_ticker.items():
            elapsed_quarters = max(row["quarter"] for row in rows)
            multiplier = 4 / elapsed_quarters
            latest = max(rows, key=lambda row: row["quarter"])
            annualized = {
                "ticker": ticker,
                "period_year": current_year,
                "quarter": 0,
                "report_date": latest.get("report_date"),
                "currency": latest.get("currency"),
                "is_annualized": True,
            }
            for field in fields:
                values = [row[field] for row in rows if row.get(field) is not None]
                annualized[field] = (
                    sum(values) * multiplier if values else None
                )
            for field in balance_fields:
                annualized[field] = next(
                    (
                        row[field]
                        for row in sorted(
                            rows,
                            key=lambda row: row["quarter"],
                            reverse=True,
                        )
                        if row.get(field) is not None
                    ),
                    None,
                )

            net_income = annualized["net_income"]
            revenue = annualized["revenue"]
            equity = annualized["total_equity"]
            assets = annualized["total_assets"]
            debt = annualized["total_debt"]
            annualized["roe"] = (
                net_income / equity * 100
                if net_income is not None and equity is not None and equity > 0
                else None
            )
            annualized["roa"] = (
                net_income / assets * 100
                if net_income is not None and assets is not None and assets > 0
                else None
            )
            annualized["der"] = (
                debt / equity
                if debt is not None and equity is not None and equity > 0
                else None
            )
            annualized["net_profit_margin"] = (
                net_income / revenue * 100
                if net_income is not None and revenue is not None and revenue > 0
                else None
            )
            annualized_rows.append(annualized)
        return annualized_rows

    def fetch_daily_ratios(
        self,
        tickers: List[str],
        delay_sec: float = 0.5,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> Dict[str, Any]:
        """
        Mengambil rasio valuasi harian (P/E, PBV, Market Cap, Dividend Yield, EPS).
        """
        initialize_market_database()
        today_str = datetime.now().strftime("%Y-%m-%d")
        fund_rows = []
        universe_updates = []
        success_count = 0
        errors = []

        print(f"[Fundamental] Memulai penarikan rasio valuasi harian untuk {len(tickers)} saham...")

        for idx, raw_ticker in enumerate(tickers, start=1):
            clean_ticker = self._normalize_ticker(raw_ticker)
            yf_symbol = self._ensure_jk_suffix(clean_ticker)

            try:
                # 1. Coba via yfinance jika tersedia
                if yf is not None:
                    t = yf.Ticker(yf_symbol)
                    info = t.info or {}
                else:
                    # 2. Fallback via Yahoo Finance API langsung
                    url = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{yf_symbol}?modules=summaryDetail,defaultKeyStatistics,financialData,price"
                    resp = requests.get(url, headers=self.headers, timeout=10)
                    if resp.status_code != 200:
                        raise requests.HTTPError(
                            f"Yahoo Finance mengembalikan HTTP {resp.status_code}"
                        )
                    data = resp.json()
                    result = data.get("quoteSummary", {}).get("result", [{}])[0]
                    summary = result.get("summaryDetail", {})
                    stats = result.get("defaultKeyStatistics", {})
                    financials = result.get("financialData", {})
                    price = result.get("price", {})

                    def _raw(d, key):
                        v = d.get(key)
                        return v.get("raw") if isinstance(v, dict) else v

                    info = {
                        "shortName": _raw(price, "shortName"),
                        "sector": _raw(price, "sector"),
                        "marketCap": _raw(summary, "marketCap"),
                        "trailingPE": _raw(summary, "trailingPE"),
                        "forwardPE": _raw(summary, "forwardPE"),
                        "priceToBook": _raw(stats, "priceToBook"),
                        "priceToSalesTrailing12Months": _raw(summary, "priceToSalesTrailing12Months"),
                        "dividendYield": _raw(summary, "dividendYield"),
                        "trailingEps": _raw(stats, "trailingEps"),
                        "sharesOutstanding": _raw(stats, "sharesOutstanding"),
                    }

                # Parsing nilai
                market_cap = info.get("marketCap")
                pe_ratio = info.get("trailingPE")
                forward_pe = info.get("forwardPE")
                pbv_ratio = info.get("priceToBook")
                ps_ratio = info.get("priceToSalesTrailing12Months")
                div_yield = info.get("dividendYield")
                if div_yield is not None and div_yield < 1.0:
                    div_yield = div_yield * 100.0  # Konversi ke persen
                eps_ttm = info.get("trailingEps")

                fund_rows.append({
                    "ticker": clean_ticker,
                    "date": today_str,
                    "market_cap": market_cap,
                    "pe_ratio": pe_ratio,
                    "forward_pe": forward_pe,
                    "pbv_ratio": pbv_ratio,
                    "ps_ratio": ps_ratio,
                    "dividend_yield": div_yield,
                    "eps_ttm": eps_ttm,
                })

                # Update nama & sektor perusahaan jika tersedia
                comp_name = info.get("shortName") or info.get("longName")
                sector = info.get("sector")
                if comp_name or sector:
                    universe_updates.append({
                        "ticker": clean_ticker,
                        "company_name": comp_name,
                        "sector": sector,
                        "shares_outstanding": info.get("sharesOutstanding"),
                    })

                success_count += 1
                if idx % 10 == 0 or idx == len(tickers):
                    print(
                        f"[Fundamental] Progress: {idx}/{len(tickers)} "
                        f"({success_count} berhasil, {len(errors)} gagal)"
                    )

            except Exception as exc:
                errors.append(f"{clean_ticker}: {type(exc).__name__}: {exc}")
            finally:
                self._report_progress(progress_callback, "Rasio harian", idx, len(tickers))
                if idx < len(tickers):
                    time.sleep(delay_sec)

        # Simpan ke Database
        saved_fund = upsert_daily_fundamental(fund_rows)
        if universe_updates:
            upsert_stock_universe(universe_updates)

        return {
            "success": not errors,
            "processed": len(tickers),
            "succeeded": success_count,
            "saved_fundamental": saved_fund,
            "errors": errors,
        }

    def _extract_statement_rows(
        self,
        ticker: str,
        df_inc,
        df_bal,
        df_cf,
        is_annual: bool = False,
        currency: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        rows = []
        if df_inc is None or df_inc.empty:
            return rows

        cols = list(df_inc.columns)
        for col_dt in cols:
            dt = pd.to_datetime(col_dt)
            year = int(dt.year)
            quarter = 0 if is_annual else int((dt.month - 1) // 3 + 1)

            def _get_val(df, row_names):
                if df is None or df.empty:
                    return None
                for name in row_names:
                    if name in df.index and col_dt in df.columns:
                        v = df.loc[name, col_dt]
                        try:
                            if v is not None and not pd.isna(v):
                                return float(v)
                        except Exception:
                            pass
                return None

            revenue = _get_val(df_inc, ["Total Revenue", "Operating Revenue", "Revenue"])
            gross_profit = _get_val(df_inc, ["Gross Profit"])
            operating_profit = _get_val(df_inc, ["Operating Income", "Operating Profit"])
            net_income = _get_val(df_inc, ["Net Income", "Net Income Common Stockholders"])
            total_assets = _get_val(df_bal, ["Total Assets"])
            total_debt = _get_val(df_bal, ["Total Debt", "Long Term Debt"])
            total_equity = _get_val(df_bal, ["Stockholders Equity", "Total Equity Gross Minority Interest"])
            cash_flow = _get_val(df_cf, ["Operating Cash Flow", "Cash Flowsfromusedin Operating Activities"])
            eps = _get_val(df_inc, ["Basic EPS", "Diluted EPS", "EPS"])

            # Kalkulasi rasio derivatif
            roe = (net_income / total_equity * 100.0) if (net_income and total_equity and total_equity > 0) else None
            roa = (net_income / total_assets * 100.0) if (net_income and total_assets and total_assets > 0) else None
            der = (total_debt / total_equity) if (total_debt and total_equity and total_equity > 0) else None
            npm = (net_income / revenue * 100.0) if (net_income and revenue and revenue > 0) else None

            rows.append({
                "ticker": ticker,
                "period_year": year,
                "quarter": quarter,
                "revenue": revenue,
                "gross_profit": gross_profit,
                "operating_profit": operating_profit,
                "net_income": net_income,
                "total_assets": total_assets,
                "total_debt": total_debt,
                "total_equity": total_equity,
                "operating_cash_flow": cash_flow,
                "eps": eps,
                "currency": currency,
                "roe": roe,
                "roa": roa,
                "der": der,
                "net_profit_margin": npm,
                "report_date": dt.strftime("%Y-%m-%d"),
            })
        return rows

    def fetch_quarterly_statements(
        self,
        tickers: List[str],
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        max_workers: int = 6,
    ) -> Dict[str, Any]:
        """
        Mengambil data Laporan Keuangan kuartalan (Q1, Q2, Q3, Q4) untuk seluruh kuartal yang tersedia.
        """
        if yf is None:
            print("[Fundamental] Warning: yfinance belum terinstall.")
            return {"success": False, "errors": ["yfinance belum terpasang."]}

        initialize_market_database()
        stmt_rows = []
        success_count = 0
        errors = []

        print(f"[Fundamental] Memulai penarikan Laporan Keuangan kuartalan untuk {len(tickers)} saham...")

        def fetch_ticker(raw_ticker: str) -> List[Dict[str, Any]]:
            clean_ticker = self._normalize_ticker(raw_ticker)
            yf_symbol = self._ensure_jk_suffix(clean_ticker)
            ticker = yf.Ticker(yf_symbol)
            financial_currency = (ticker.info or {}).get("financialCurrency")
            return self._extract_statement_rows(
                clean_ticker,
                ticker.quarterly_income_stmt,
                ticker.quarterly_balance_sheet,
                ticker.quarterly_cashflow,
                is_annual=False,
                currency=financial_currency,
            )

        worker_count = max(1, max_workers)
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = {
                executor.submit(fetch_ticker, raw_ticker): raw_ticker
                for raw_ticker in tickers
            }
            for idx, future in enumerate(as_completed(futures), start=1):
                clean_ticker = self._normalize_ticker(futures[future])
                try:
                    extracted = future.result()
                    if extracted:
                        stmt_rows.extend(extracted)
                        success_count += 1
                    else:
                        errors.append(
                            f"{clean_ticker}: laporan kuartalan tidak tersedia."
                        )
                except Exception as exc:
                    errors.append(f"{clean_ticker}: {type(exc).__name__}: {exc}")

                if idx % 10 == 0 or idx == len(tickers):
                    print(
                        f"[Quarterly] Progress: {idx}/{len(tickers)} "
                        f"({success_count} berhasil, {len(errors)} gagal)"
                    )
                self._report_progress(
                    progress_callback,
                    "Laporan kuartalan",
                    idx,
                    len(tickers),
                )

        annualized_rows = self._annualize_current_year_rows(stmt_rows)
        if annualized_rows:
            conn = get_market_connection()
            try:
                actual_annual_tickers = {
                    row["ticker"]
                    for row in conn.execute(
                        """SELECT ticker FROM financial_statements
                           WHERE period_year = ? AND quarter = 0
                             AND is_annualized = 0""",
                        (datetime.now().year,),
                    )
                }
            finally:
                conn.close()
            annualized_rows = [
                row
                for row in annualized_rows
                if row["ticker"] not in actual_annual_tickers
            ]
        saved_stmts = upsert_financial_statements(stmt_rows + annualized_rows)
        return {
            "success": not errors,
            "processed": len(tickers),
            "succeeded": success_count,
            "saved_statements": saved_stmts,
            "saved_annualized": len(annualized_rows),
            "errors": errors,
        }

    def fetch_annual_statements(
        self,
        tickers: List[str],
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        max_workers: int = 6,
    ) -> Dict[str, Any]:
        """
        Mengambil data Laporan Keuangan Tahunan (Full Year / FY) hingga 5 tahun terakhir
        (disimpan dengan quarter = 0).
        """
        if yf is None:
            print("[Fundamental] Warning: yfinance belum terinstall.")
            return {"success": False, "errors": ["yfinance belum terpasang."]}

        initialize_market_database()
        stmt_rows = []
        success_count = 0
        errors = []

        print(f"[Fundamental] Memulai penarikan Laporan Keuangan TAHUNAN (5 Tahun Terakhir) untuk {len(tickers)} saham...")

        def fetch_ticker(raw_ticker: str) -> List[Dict[str, Any]]:
            clean_ticker = self._normalize_ticker(raw_ticker)
            yf_symbol = self._ensure_jk_suffix(clean_ticker)
            ticker = yf.Ticker(yf_symbol)
            financial_currency = (ticker.info or {}).get("financialCurrency")
            return self._extract_statement_rows(
                clean_ticker,
                ticker.financials,
                ticker.balance_sheet,
                ticker.cashflow,
                is_annual=True,
                currency=financial_currency,
            )

        worker_count = max(1, max_workers)
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = {
                executor.submit(fetch_ticker, raw_ticker): raw_ticker
                for raw_ticker in tickers
            }
            for idx, future in enumerate(as_completed(futures), start=1):
                clean_ticker = self._normalize_ticker(futures[future])
                try:
                    extracted = future.result()
                    if extracted:
                        stmt_rows.extend(extracted)
                        success_count += 1
                    else:
                        errors.append(
                            f"{clean_ticker}: laporan tahunan tidak tersedia."
                        )
                except Exception as exc:
                    errors.append(f"{clean_ticker}: {type(exc).__name__}: {exc}")

                if idx % 10 == 0 or idx == len(tickers):
                    print(
                        f"[Annual 5Y] Progress: {idx}/{len(tickers)} "
                        f"({success_count} berhasil, {len(errors)} gagal)"
                    )
                self._report_progress(
                    progress_callback,
                    "Laporan tahunan",
                    idx,
                    len(tickers),
                )

        saved_stmts = upsert_financial_statements(stmt_rows)
        return {
            "success": not errors,
            "processed": len(tickers),
            "succeeded": success_count,
            "saved_annual_statements": saved_stmts,
            "errors": errors,
        }

    def execute_fundamental_pipeline(
        self,
        tickers: Optional[List[str]] = None,
        fetch_statements: bool = False,
        fetch_annual_5y: bool = False,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        fetch_ratios: bool = True,
        max_workers: int = 6,
    ) -> Dict[str, Any]:
        """
        Menjalankan pipeline fundamental dari universe saham Yahoo Finance.
        """
        print("=== [FUNDAMENTAL PIPELINE STARTED] ===")
        if not tickers:
            tickers = get_active_tickers()
            if not tickers:
                universe_result = self.sync_yahoo_stock_universe(
                    progress_callback=progress_callback,
                )
                tickers = get_active_tickers()
        else:
            universe_result = None

        ratios_result = (
            self.fetch_daily_ratios(tickers, progress_callback=progress_callback)
            if fetch_ratios
            else {}
        )
        statements_result = {}
        annual_result = {}

        if fetch_annual_5y:
            annual_result = self.fetch_annual_statements(
                tickers,
                progress_callback=progress_callback,
                max_workers=max_workers,
            )
        if fetch_statements or fetch_annual_5y:
            statements_result = self.fetch_quarterly_statements(
                tickers,
                progress_callback=progress_callback,
                max_workers=max_workers,
            )

        print("=== [FUNDAMENTAL PIPELINE COMPLETED] ===")
        return {
            "success": (
                ratios_result.get("success", True)
                and statements_result.get("success", True)
                and annual_result.get("success", True)
            ),
            "universe": universe_result,
            "ratios": ratios_result,
            "statements": statements_result,
            "annual_5y": annual_result,
        }
