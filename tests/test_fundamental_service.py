import pandas as pd
import pytest

import services.fundamental_service as fundamental_service
from core.market_db import initialize_market_database, upsert_financial_statements
from services.fundamental_service import FundamentalService


def test_extract_statement_rows_includes_eps():
    service = FundamentalService()
    income = pd.DataFrame(
        {"2024-12-31": [1000.0, 100.0, 10.0]},
        index=["Total Revenue", "Net Income", "Basic EPS"],
    )
    balance = pd.DataFrame(
        {"2024-12-31": [500.0, 200.0]},
        index=["Total Assets", "Stockholders Equity"],
    )
    cashflow = pd.DataFrame(
        {"2024-12-31": [50.0]},
        index=["Operating Cash Flow"],
    )

    rows = service._extract_statement_rows(
        "TEST",
        income,
        balance,
        cashflow,
        is_annual=True,
        currency="USD",
    )

    assert rows[0]["quarter"] == 0
    assert rows[0]["eps"] == 10.0
    assert rows[0]["currency"] == "USD"
    assert rows[0]["revenue"] == 1000.0


def test_annualizes_current_year_flows_and_uses_latest_balance():
    quarterly_rows = [
        {
            "ticker": "TEST",
            "period_year": 2026,
            "quarter": 2,
            "revenue": 120.0,
            "net_income": 30.0,
            "eps": 3.0,
            "operating_cash_flow": 25.0,
            "total_assets": 600.0,
            "total_debt": 220.0,
            "total_equity": 280.0,
            "report_date": "2026-06-30",
        },
        {
            "ticker": "TEST",
            "period_year": 2026,
            "quarter": 1,
            "revenue": 100.0,
            "net_income": 20.0,
            "eps": 2.0,
            "operating_cash_flow": 15.0,
            "total_assets": 500.0,
            "total_debt": 200.0,
            "total_equity": 250.0,
            "report_date": "2026-03-31",
        },
        {
            "ticker": "TEST",
            "period_year": 2025,
            "quarter": 4,
            "revenue": 1000.0,
        },
    ]

    annualized = FundamentalService._annualize_current_year_rows(
        quarterly_rows,
        year=2026,
    )[0]

    assert annualized["quarter"] == 0
    assert annualized["is_annualized"] is True
    assert annualized["revenue"] == 440.0
    assert annualized["net_income"] == 100.0
    assert annualized["eps"] == 10.0
    assert annualized["total_assets"] == 600.0
    assert annualized["report_date"] == "2026-06-30"
    assert annualized["roe"] == pytest.approx(100 / 280 * 100)


def test_yahoo_universe_fetch_is_paginated_and_filters_non_jk_quotes(monkeypatch):
    class FakeResponse:
        def __init__(self, payload, text=""):
            self.payload = payload
            self.text = text

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeSession:
        def __init__(self):
            self.headers = {}
            self.offsets = []

        def get(self, url, timeout):
            if url == "https://fc.yahoo.com":
                return FakeResponse({})
            return FakeResponse({}, text="crumb")

        def post(self, url, params, json, timeout):
            self.offsets.append(json["offset"])
            quotes = [
                {
                    "symbol": "BBCA.JK",
                    "longName": "Bank Central Asia Tbk",
                    "sector": "Financial Services",
                },
                {"symbol": "OTHER", "longName": "Not IDX"},
            ]
            return FakeResponse(
                {
                    "finance": {
                        "result": [
                            {
                                "total": 3,
                                "quotes": quotes if json["offset"] == 0 else [
                                    {"symbol": "BMRI.JK", "shortName": "Bank Mandiri"}
                                ],
                            }
                        ]
                    }
                }
            )

    fake_session = FakeSession()
    monkeypatch.setattr(
        fundamental_service.requests,
        "Session",
        lambda: fake_session,
    )
    progress = []

    rows = FundamentalService().fetch_yahoo_stock_universe(
        progress_callback=lambda stage, current, total: progress.append(
            (stage, current, total)
        )
    )

    assert [row["ticker"] for row in rows] == ["BBCA", "BMRI"]
    assert rows[0]["company_name"] == "Bank Central Asia Tbk"
    assert fake_session.offsets == [0, 2]
    assert progress[-1] == ("Universe Yahoo Finance", 3, 3)


def test_estimated_annual_rows_do_not_overwrite_actual_reports(tmp_path):
    database_file = tmp_path / "market_data.db"
    initialize_market_database(database_file)
    actual = {
        "ticker": "TEST",
        "period_year": 2026,
        "quarter": 0,
        "revenue": 1000.0,
        "net_income": 100.0,
        "is_annualized": False,
    }
    estimate = {
        "ticker": "TEST",
        "period_year": 2026,
        "quarter": 0,
        "revenue": 440.0,
        "net_income": 40.0,
        "is_annualized": True,
    }

    upsert_financial_statements([actual], database_file=database_file)
    upsert_financial_statements([estimate], database_file=database_file)

    import sqlite3

    with sqlite3.connect(database_file) as connection:
        row = connection.execute(
            """SELECT revenue, net_income, is_annualized
               FROM financial_statements
               WHERE ticker = 'TEST' AND period_year = 2026 AND quarter = 0"""
        ).fetchone()

    assert row == (1000.0, 100.0, 0)


def test_pipeline_can_sync_all_reports_without_refetching_daily_ratios(monkeypatch):
    service = FundamentalService()

    def unexpected_ratio_fetch(*args, **kwargs):
        raise AssertionError("daily ratios should not be fetched")

    monkeypatch.setattr(service, "fetch_daily_ratios", unexpected_ratio_fetch)
    monkeypatch.setattr(
        service,
        "fetch_annual_statements",
        lambda tickers, **kwargs: {
            "success": True,
            "processed": len(tickers),
            "succeeded": len(tickers),
            "saved_annual_statements": 10,
            "errors": [],
        },
    )
    monkeypatch.setattr(
        service,
        "fetch_quarterly_statements",
        lambda tickers, **kwargs: {
            "success": True,
            "processed": len(tickers),
            "succeeded": len(tickers),
            "saved_statements": 5,
            "saved_annualized": 1,
            "errors": [],
        },
    )

    result = service.execute_fundamental_pipeline(
        tickers=["AALI", "AADI"],
        fetch_statements=True,
        fetch_annual_5y=True,
        fetch_ratios=False,
    )

    assert result["success"] is True
    assert result["ratios"] == {}
    assert result["annual_5y"]["saved_annual_statements"] == 10
    assert result["statements"]["saved_annualized"] == 1
