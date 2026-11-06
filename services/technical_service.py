import csv
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional

try:
    import win32com.client
except ImportError:
    win32com = None

from core.market_db import (
    MARKET_DB_FILE,
    initialize_market_database,
    upsert_stock_universe,
    upsert_daily_technical,
)
from services.scalpingmonitor_v3 import (
    refresh_eod_rankings,
    upsert_v3_eod_observations,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EOD_APX_PATH = BASE_DIR / "TechnicalDaily.apx"
EOD_BUFFER_PATH = DATA_DIR / "_eod_tech_buffer.csv"
EOD_HISTORY_BUFFER_PATH = DATA_DIR / "_eod_tech_history_buffer.csv"


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if not s or s.lower() in ("nan", "null", "none", "#n/a", "1.#r", "-1.#j"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _safe_int(val: Any) -> Optional[int]:
    f = _safe_float(val)
    return int(round(f)) if f is not None else None


class TechnicalDailyService:
    """
    Menjalankan proses Exploration EOD di AmiBroker dan mengimpor
    hasil indikator teknikal ke database SQLite market_data.db.
    """

    def __init__(
        self,
        apx_path: Optional[Path] = None,
        buffer_path: Optional[Path] = None,
        database_file: Optional[Path] = None,
    ):
        self.apx_path = apx_path or EOD_APX_PATH
        self.buffer_path = buffer_path or EOD_BUFFER_PATH
        self.database_file = database_file or MARKET_DB_FILE
        self.AB = None
        self.analysis = None

    def connect(self):
        if win32com is None:
            raise RuntimeError("win32com module tidak ditemukan. Jalankan: pip install pywin32")

        if self.AB is None:
            print("[AmiBroker] Connecting to AmiBroker Application...")
            self.AB = win32com.client.Dispatch("Broker.Application")
            print("[AmiBroker] CONNECTED.")
        return True

    def _create_analysis_file(self, bars: int) -> Path:
        tree = ET.parse(self.apx_path)
        root = tree.getroot()
        general = root.find("General")
        if general is None:
            raise ValueError(f"General section tidak ditemukan: {self.apx_path}")
        range_amount = general.find("RangeAmount")
        if range_amount is None:
            raise ValueError(f"RangeAmount tidak ditemukan: {self.apx_path}")
        range_amount.text = str(bars)
        formula_path = general.find("FormulaPath")
        if formula_path is not None:
            formula_path.text = str(self.apx_path.with_suffix(".afl"))
        formula_content = general.find("FormulaContent")
        if formula_content is not None:
            formula_content.text = self.apx_path.with_suffix(".afl").read_text(
                encoding="utf-8-sig"
            )
        for node in root.iter("RangeLength"):
            node.text = str(bars)

        self.buffer_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".apx",
            prefix="TechnicalDaily_",
            dir=self.buffer_path.parent,
            delete=False,
        ) as analysis_file:
            tree.write(analysis_file, encoding="utf-8", xml_declaration=True)
            return Path(analysis_file.name)

    def run_eod_exploration(
        self,
        timeout_sec: int = 180,
        *,
        history_bars: int = 0,
    ) -> bool:
        self.connect()

        if not self.apx_path.exists():
            raise FileNotFoundError(f"File APX tidak ditemukan: {self.apx_path}")

        if history_bars < 0:
            raise ValueError("history_bars tidak boleh negatif.")
        analysis_path = self._create_analysis_file(
            history_bars if history_bars > 1 else 1
        )
        output_buffer = (
            EOD_HISTORY_BUFFER_PATH if history_bars > 1 else self.buffer_path
        )
        print(f"[AmiBroker] Membuka project: {analysis_path.name}", flush=True)
        try:
            return self._run_analysis(
                analysis_path,
                output_buffer,
                timeout_sec,
                history_bars,
            )
        finally:
            analysis_path.unlink(missing_ok=True)

    def _run_analysis(self, analysis_path, output_buffer, timeout_sec, history_bars):
        self.analysis = self.AB.AnalysisDocs.Open(str(analysis_path))
        if self.analysis is None:
            raise RuntimeError("Gagal membuka file APX di AmiBroker.")

        mode = f"{history_bars} bar harian" if history_bars > 1 else "bar harian terakhir"
        print(f"[AmiBroker] Menjalankan Exploration EOD ({mode})...", flush=True)
        self.analysis.Run(1)  # 1 = Exploration

        start_t = time.time()
        while self.analysis.IsBusy:
            time.sleep(0.3)
            if time.time() - start_t > timeout_sec:
                raise TimeoutError("Exploration AmiBroker memakan waktu terlalu lama (timeout).")

        print("[AmiBroker] Exploration SELESAI.", flush=True)

        # Export ke temporary buffer
        output_buffer.parent.mkdir(parents=True, exist_ok=True)
        if output_buffer.exists():
            try:
                output_buffer.unlink()
            except PermissionError:
                pass

        print(f"[AmiBroker] Mengekspor ke buffer: {output_buffer}", flush=True)
        self.analysis.Export(str(output_buffer), 0)

        # Tunggu buffer terisi
        for _ in range(50):
            if output_buffer.exists() and output_buffer.stat().st_size > 0:
                print(f"[AmiBroker] Buffer data siap ({output_buffer.stat().st_size} bytes)", flush=True)
                return True
            time.sleep(0.1)

        raise RuntimeError("Gagal mengekspor buffer hasil exploration dari AmiBroker.")

    def ingest_buffer(self, buffer_file: Optional[Path] = None) -> Dict[str, Any]:
        """
        Membaca buffer CSV hasil scan AmiBroker dan menyimpannya ke database.
        Mendukung format EOD (_eod_tech_buffer.csv) maupun live buffer (_scan_buffer.csv).
        """
        active_buffer = buffer_file or self.buffer_path
        live_buffer = DATA_DIR / "_scan_buffer.csv"

        if not active_buffer.exists():
            if live_buffer.exists():
                print(f"[AmiBroker] Membaca dari buffer live: {live_buffer.name}", flush=True)
                active_buffer = live_buffer
            else:
                raise FileNotFoundError(f"File buffer tidak ditemukan: {active_buffer}")

        initialize_market_database(self.database_file)

        universe_rows = []
        tech_rows = []
        extracted_dates = set()

        with open(active_buffer, "r", encoding="utf-8-sig", errors="ignore") as f:
            reader = csv.DictReader(f)
            reader.fieldnames = [name.strip() for name in (reader.fieldnames or [])]

            for row in reader:
                ticker = row.get("Ticker", "").strip().upper()
                if not ticker or len(ticker) < 4:
                    continue

                # Normalisasi tanggal
                date_val = row.get("Date", "").strip()
                if not date_val:
                    raw_dt = row.get("Date/Time", "").strip()
                    if "/" in raw_dt:
                        parts = raw_dt.split()[0].split("/")
                        if len(parts) == 3:
                            # Format DD/MM/YYYY -> YYYY-MM-DD
                            date_val = f"{parts[2]}-{parts[1]}-{parts[0]}"
                if not date_val:
                    date_val = datetime.now().strftime("%Y-%m-%d")

                extracted_dates.add(date_val)

                # Record Universe
                universe_rows.append({
                    "ticker": ticker,
                    "is_active": 1,
                })

                # Mapping fleksibel untuk EOD maupun live scan
                close_val = _safe_float(row.get("Close") or row.get("Last Price"))
                high_val = _safe_float(row.get("High") or row.get("DEBUG Daily High"))
                low_val = _safe_float(row.get("Low") or row.get("DEBUG Daily Low"))
                open_val = _safe_float(row.get("Open") or row.get("DEBUG Prev Close"))
                vol_val = _safe_float(row.get("Volume"))
                val_val = _safe_float(row.get("Value"))
                today_pct = _safe_float(row.get("Today %"))

                s1_val = _safe_float(row.get("S1"))
                s2_val = _safe_float(row.get("S2"))
                r1_val = _safe_float(row.get("R1"))
                r2_val = _safe_float(row.get("R2"))

                h52_val = _safe_float(row.get("52W High") or row.get("52 Week High"))
                l52_val = _safe_float(row.get("52W Low") or row.get("52 Week Low"))
                f_high = _safe_float(row.get("Fractal High") or row.get("Last Structure Price"))
                f_low = _safe_float(row.get("Fractal Low"))
                chart_st = row.get("Chart Status", "").strip()

                tech_rows.append({
                    "ticker": ticker,
                    "date": date_val,
                    "open": open_val,
                    "high": high_val,
                    "low": low_val,
                    "close": close_val,
                    "volume": vol_val,
                    "value": val_val,
                    "daily_value": val_val,
                    "today_pct": today_pct,
                    "ma20": _safe_float(row.get("MA20")),
                    "ma50": _safe_float(row.get("MA50")),
                    "ma100": _safe_float(row.get("MA100")),
                    "ma200": _safe_float(row.get("MA200")),
                    "supertrend": _safe_float(row.get("Supertrend")),
                    "supertrend_dir": _safe_int(row.get("SupertrendDir")),
                    "sar": _safe_float(row.get("SAR")),
                    "s1": s1_val,
                    "s2": s2_val,
                    "r1": r1_val,
                    "r2": r2_val,
                    "high_52w": h52_val,
                    "low_52w": l52_val,
                    "fractal_high": f_high,
                    "fractal_low": f_low,
                    "chart_status": chart_st,
                    "rsi14": _safe_float(row.get("RSI14")),
                    "vma20": _safe_float(row.get("VMA20")),
                    "ma8_daily": _safe_float(row.get("MA8 Daily")),
                    "range_pct": _safe_float(row.get("Range %")),
                    "atr14": _safe_float(row.get("ATR14")),
                    "atr14_pct": _safe_float(
                        row.get("ATR14 %") or row.get("ATR14%")
                    ),
                    "ma13": _safe_float(row.get("MA13 Daily") or row.get("MA13")),
                    "ma55": _safe_float(row.get("MA55 Daily") or row.get("MA55")),
                    "vma60": _safe_float(row.get("VMA60")),
                    "roc1d": _safe_float(row.get("ROC1d")),
                    "roc1w": _safe_float(row.get("ROC1w")),
                    "roc1m": _safe_float(row.get("ROC1m")),
                    "roc3m": _safe_float(row.get("ROC3m")),
                    "roc6m": _safe_float(row.get("ROC6m")),
                    "rs1d": _safe_float(row.get("RS1d")),
                    "rs1w": _safe_float(row.get("RS1w")),
                    "rs1m": _safe_float(row.get("RS1m")),
                    "rs3m": _safe_float(row.get("RS3m")),
                    "rs6m": _safe_float(row.get("RS6m")),
                    "support1_source": row.get("Support1 Source", "").strip(),
                    "support1_is_52w_low": _safe_int(row.get("Support1 52W Low")),
                    "ihsg_close": _safe_float(row.get("IHSG Close")),
                    "ihsg_atr14_pct": _safe_float(row.get("IHSG ATR14 %")),
                    "ihsg_roc1d": _safe_float(row.get("IHSG ROC1d")),
                    "ihsg_roc1w": _safe_float(row.get("IHSG ROC1w")),
                    "ihsg_roc1m": _safe_float(row.get("IHSG ROC1m")),
                    "ihsg_roc3m": _safe_float(row.get("IHSG ROC3m")),
                    "ihsg_roc6m": _safe_float(row.get("IHSG ROC6m")),
                    "ihsg_rs1d": _safe_float(row.get("IHSG RS1d")),
                    "ihsg_rs1w": _safe_float(row.get("IHSG RS1w")),
                    "ihsg_rs1m": _safe_float(row.get("IHSG RS1m")),
                    "ihsg_rs3m": _safe_float(row.get("IHSG RS3m")),
                    "ihsg_rs6m": _safe_float(row.get("IHSG RS6m")),
                    "ihsg_weighted_rs_score": _safe_float(
                        row.get("IHSG Weighted RS Score")
                    ),
                })

        # Simpan ke Database
        inserted_universe = upsert_stock_universe(
            universe_rows,
            database_file=self.database_file,
        )
        inserted_tech = upsert_daily_technical(
            tech_rows,
            database_file=self.database_file,
        )
        v3_inserted = upsert_v3_eod_observations(tech_rows)
        v3_rankings = refresh_eod_rankings(
            source_database=self.database_file,
        )

        return {
            "success": True,
            "tickers_count": len(tech_rows),
            "dates": sorted(extracted_dates),
            "inserted_universe": inserted_universe,
            "inserted_tech": inserted_tech,
            "v3_technical_rows": v3_inserted,
            "v3_rankings": v3_rankings,
        }

    def execute_eod_pipeline(self) -> Dict[str, Any]:
        """
        Menjalankan seluruh alur EOD: Amibroker Exploration -> Ingestion -> Database.
        """
        print("=== [EOD TECHNICAL PIPELINE STARTED] ===")
        self.run_eod_exploration()
        result = self.ingest_buffer()
        print(f"=== [EOD TECHNICAL COMPLETED]: {result['inserted_tech']} baris saham disimpan ===")
        return result
