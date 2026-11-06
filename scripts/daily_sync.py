import argparse
import sys
from pathlib import Path
from datetime import datetime

# Pastikan root direktori terdaftar di sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.market_db import initialize_market_database, get_active_tickers
from services.technical_service import EOD_HISTORY_BUFFER_PATH, TechnicalDailyService
from services.fundamental_service import FundamentalService


def run_pipeline(sync_tech: bool = True, sync_fund: bool = True, fetch_statements: bool = False, fetch_annual_5y: bool = False, ingest_only: bool = False):
    print("=" * 65)
    print(f" MARKET DATA SYNC RUNNER - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 65)

    # 1. Inisialisasi Database
    initialize_market_database()

    # 2. Pipeline Technical AmiBroker
    if sync_tech:
        tech_service = TechnicalDailyService()
        try:
            if ingest_only:
                print("\n[Mode] Ingest Only: Membaca buffer CSV yang sudah ada...")
                res = tech_service.ingest_buffer()
            else:
                print("\n[AmiBroker] Memulai otomasi Exploration Technical...")
                res = tech_service.execute_eod_pipeline()
            print(f"-> Sukses mengimpor {res['inserted_tech']} data teknikal saham.")
        except Exception as e:
            print(f"[Error Technical] Gagal menjalankan pipeline technical: {e}")

    # 3. Pipeline Fundamental Scraper
    if sync_fund:
        fund_service = FundamentalService()
        try:
            active_tickers = get_active_tickers()
            print(f"\n[Fundamental] Memulai sinkronisasi fundamental untuk {len(active_tickers)} ticker...")
            res = fund_service.execute_fundamental_pipeline(
                tickers=active_tickers,
                fetch_statements=fetch_statements,
                fetch_annual_5y=fetch_annual_5y
            )
            if res.get("error"):
                print(f"[Error Fundamental] {res['error']}")
            else:
                ratio_result = res["ratios"]
                print(
                    f"-> Rasio harian: {ratio_result['succeeded']}/"
                    f"{ratio_result['processed']} ticker; "
                    f"{ratio_result['saved_fundamental']} baris disimpan."
                )
                for label, key, saved_key in (
                    ("kuartalan", "statements", "saved_statements"),
                    ("tahunan", "annual_5y", "saved_annual_statements"),
                ):
                    stage_result = res.get(key, {})
                    if stage_result:
                        print(
                            f"-> Laporan {label}: {stage_result['succeeded']}/"
                            f"{stage_result['processed']} ticker; "
                            f"{stage_result[saved_key]} baris disimpan."
                        )
                for key in ("ratios", "statements", "annual_5y"):
                    for error in res.get(key, {}).get("errors", []):
                        print(f"[Fundamental] {error}")
        except Exception as e:
            print(f"[Error Fundamental] Gagal menjalankan pipeline fundamental: {e}")

    print("\n" + "=" * 65)
    print(" SYNC SELESAI. Database siap digunakan untuk Screener!")
    print("=" * 65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Market Data EOD Sync Pipeline (Technical & Fundamental)")
    parser.add_argument("--all", action="store_true", help="Jalankan seluruh pipeline (Technical + Fundamental)")
    parser.add_argument("--tech", action="store_true", help="Hanya jalankan pipeline Technical AmiBroker")
    parser.add_argument("--fund", action="store_true", help="Hanya jalankan pipeline Fundamental Scraper")
    parser.add_argument("--statements", action="store_true", help="Ikut menarik laporan keuangan kuartalan")
    parser.add_argument("--annual", "--5y", dest="annual", action="store_true", help="Menarik laporan keuangan tahunan 5 tahun terakhir")
    parser.add_argument("--ingest-only", action="store_true", help="Hanya membaca buffer CSV yang sudah ada tanpa membuka AmiBroker")
    parser.add_argument(
        "--history",
        action="store_true",
        help="Jalankan AmiBroker TechnicalDaily untuk mengimpor histori harga dan indikator",
    )
    parser.add_argument(
        "--history-bars",
        type=int,
        default=252,
        help="Jumlah bar harian AmiBroker yang diekspor untuk --history (default: 252)",
    )

    args = parser.parse_args()

    if args.history:
        if args.history_bars < 1:
            parser.error("--history-bars harus minimal 1.")
        initialize_market_database()
        tech_service = TechnicalDailyService()
        tech_service.run_eod_exploration(history_bars=args.history_bars)
        result = tech_service.ingest_buffer(buffer_file=EOD_HISTORY_BUFFER_PATH)
        print(
            f"\n[History] {result['inserted_tech']} baris teknikal EOD "
            f"disimpan untuk {result['tickers_count']} ticker."
        )
        raise SystemExit(0)

    # Default behaviour jika dipanggil tanpa argumen: Jalankan seluruh pipeline
    if not (args.tech or args.fund or args.ingest_only):
        run_pipeline(sync_tech=True, sync_fund=True, fetch_statements=args.statements, fetch_annual_5y=args.annual, ingest_only=False)
    else:
        run_pipeline(
            sync_tech=(args.all or args.tech or args.ingest_only),
            sync_fund=(args.all or args.fund or args.annual),
            fetch_statements=args.statements,
            fetch_annual_5y=args.annual,
            ingest_only=args.ingest_only
        )
